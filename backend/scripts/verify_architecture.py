"""
verify_architecture.py
----------------------
Script to verify that build_unet3d() in backend/models/unet3d.py
reproduces the exact layer names, layer order, output shapes, and
parameter counts stored in best_model_float32.h5.

Exit code: 0 on PASS, 1 on FAIL.
"""

import sys
from pathlib import Path
import tensorflow as tf

# Add backend directory to sys.path so backend imports resolve cleanly
SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from models.unet3d import build_unet3d


def get_shape_str(layer):
    if layer is None:
        return "<MISSING>"
    try:
        # Prefer output_shape if available
        if hasattr(layer, 'output_shape') and layer.output_shape is not None:
            return str(layer.output_shape)
        if hasattr(layer, 'output') and hasattr(layer.output, 'shape'):
            return str(tuple(layer.output.shape))
    except Exception:
        pass
    return "<UNKNOWN>"


def verify():
    h5_path = BACKEND_DIR / "models" / "best_model_float32.h5"
    if not h5_path.exists():
        print(f"ERROR: Model file not found at {h5_path}")
        sys.exit(1)

    print(f"Loading .h5 model from: {h5_path}")
    h5_model = tf.keras.models.load_model(str(h5_path), compile=False)

    print("Building unet3d model from source...")
    new_model = build_unet3d()

    h5_layers = h5_model.layers
    new_layers = new_model.layers

    h5_count = len(h5_layers)
    new_count = len(new_layers)

    diff_table = []
    all_match = True

    max_idx = max(h5_count, new_count)
    for i in range(max_idx):
        h5_l = h5_layers[i] if i < h5_count else None
        new_l = new_layers[i] if i < new_count else None

        h5_name = h5_l.name if h5_l else "<MISSING>"
        new_name = new_l.name if new_l else "<MISSING>"

        h5_shape = get_shape_str(h5_l)
        new_shape = get_shape_str(new_l)

        names_match = (h5_name == new_name)
        shapes_match = (h5_shape == new_shape)
        match = names_match and shapes_match

        if not match:
            all_match = False

        diff_table.append({
            "idx": i,
            "h5_name": h5_name,
            "new_name": new_name,
            "h5_shape": h5_shape,
            "new_shape": new_shape,
            "match": "OK" if match else "MISMATCH"
        })

    h5_total_params = h5_model.count_params()
    new_total_params = new_model.count_params()

    h5_trainable_params = sum([tf.keras.backend.count_params(w) for w in h5_model.trainable_weights])
    new_trainable_params = sum([tf.keras.backend.count_params(w) for w in new_model.trainable_weights])

    param_match = (h5_total_params == new_total_params) and (h5_trainable_params == new_trainable_params)
    count_match = (h5_count == new_count)

    print("\n" + "=" * 105)
    print("ARCHITECTURE VERIFICATION COMPARISON TABLE")
    print("=" * 105)
    print(f"{'idx':<5} | {'h5_layer_name':<25} | {'new_layer_name':<25} | {'h5_shape':<25} | {'new_shape':<25} | {'match':<8}")
    print("-" * 125)

    for row in diff_table:
        print(f"{row['idx']:<5} | {row['h5_name']:<25} | {row['new_name']:<25} | {row['h5_shape']:<25} | {row['new_shape']:<25} | {row['match']:<8}")

    print("=" * 105)
    print(f"Layer Count:        h5={h5_count} | new={new_count} | Match={count_match}")
    print(f"Total Params:       h5={h5_total_params:,} | new={new_total_params:,} | Match={(h5_total_params == new_total_params)}")
    print(f"Trainable Params:   h5={h5_trainable_params:,} | new={new_trainable_params:,} | Match={(h5_trainable_params == new_trainable_params)}")
    print("=" * 105)

    if all_match and param_match and count_match:
        print("\nVERIFY: PASS — reconstructed architecture matches .h5 exactly")
        sys.exit(0)
    else:
        print("\nVERIFY: FAIL — see diff above")
        sys.exit(1)


if __name__ == "__main__":
    verify()
