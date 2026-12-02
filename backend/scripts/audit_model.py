import os
import sys
import tensorflow as tf

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.services.model_service import get_model, MODEL_PATH

print("Model path:", MODEL_PATH)
model = get_model()
print(f"Total layers: {len(model.layers)}")
print(f"Total params: {model.count_params():,}")

print("\n--- FINAL 5 LAYERS ---")
for l in model.layers[-5:]:
    act_name = getattr(l.activation, '__name__', str(getattr(l, 'activation', None))) if hasattr(l, 'activation') else 'N/A'
    shape = getattr(l, 'output_shape', None)
    if shape is None and hasattr(l, 'output'):
        shape = l.output.shape
    print(f"  {l.name} ({l.__class__.__name__}): shape={shape}, activation={act_name}")

print("\n--- ALL CONV3D LAYERS ---")
for idx, l in enumerate(model.layers):
    if isinstance(l, tf.keras.layers.Conv3D):
        act_name = getattr(l.activation, '__name__', str(getattr(l, 'activation', None)))
        shape = getattr(l, 'output_shape', None)
        if shape is None and hasattr(l, 'output'):
            shape = l.output.shape
        print(f"  [{idx:2d}] {l.name:15s} filters={l.filters:3d} kernel={l.kernel_size} shape={shape} act={act_name}")

print("\n--- ALL UPSAMPLING AND CONCAT LAYERS (DECODER STAGES) ---")
for idx, l in enumerate(model.layers):
    if any(k in l.name.lower() for k in ["up_sampling", "concatenate", "conv3d_transpose"]):
        shape = getattr(l, 'output_shape', None)
        if shape is None and hasattr(l, 'output'):
            shape = l.output.shape
        print(f"  [{idx:2d}] {l.name:25s} {l.__class__.__name__:20s} shape={shape}")

