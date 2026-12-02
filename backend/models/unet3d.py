"""
unet3d.py — Auditable source reconstruction of the trained
3D U-Net architecture stored in best_model_float32.h5.

This file is a DOCUMENTATION / VERIFICATION artifact.
Inference at runtime uses best_model_float32.h5 via
model_service.py — do NOT swap this in for production.

Architecture: Ronneberger-style 3D U-Net
  Encoder: 4 downsampling stages (128³→64³→32³→16³→8³)
  Bottleneck: 8³ × 256ch (conv3d_66)
  Decoder: 4 upsampling stages with skip concatenations
  Head: conv3d_74 (128³×16) → conv3d_75 (1×1×1 → 4 classes)

Reconstructed from model.summary() for viva defensibility.
"""

import tensorflow as tf
from tensorflow.keras import layers, Model


def build_unet3d(input_shape=(128, 128, 128, 3), num_classes=4) -> Model:
    """
    Build the exact 3D U-Net functional model matching best_model_float32.h5.
    
    Parameters
    ----------
    input_shape : tuple
        Spatial and channel dimensions of input volume (default: 128, 128, 128, 3).
    num_classes : int
        Number of output segmentation classes (default: 4).
        
    Returns
    -------
    tf.keras.Model
        Instantiated Keras Functional model with 77 layers.
    """
    inputs = layers.Input(shape=input_shape, name="input_layer_3")

    # ── Level 1 Encoder (128^3) ─────────────────────────────────────────────
    x = layers.Conv3D(16, (3, 3, 3), padding="same", name="conv3d_57")(inputs)
    x = layers.BatchNormalization(name="batch_normalization_54")(x)
    relu_55_skip = layers.ReLU(name="re_lu_54")(x)
    x = layers.Dropout(0.1, name="dropout_27")(relu_55_skip)
    x = layers.Conv3D(16, (3, 3, 3), padding="same", name="conv3d_58")(x)
    x = layers.BatchNormalization(name="batch_normalization_55")(x)
    re_lu_55 = layers.ReLU(name="re_lu_55")(x)
    p1 = layers.MaxPooling3D((2, 2, 2), strides=(2, 2, 2), name="max_pooling3d_12")(re_lu_55)

    # ── Level 2 Encoder (64^3) ──────────────────────────────────────────────
    x = layers.Conv3D(32, (3, 3, 3), padding="same", name="conv3d_59")(p1)
    x = layers.BatchNormalization(name="batch_normalization_56")(x)
    x = layers.ReLU(name="re_lu_56")(x)
    x = layers.Dropout(0.1, name="dropout_28")(x)
    x = layers.Conv3D(32, (3, 3, 3), padding="same", name="conv3d_60")(x)
    x = layers.BatchNormalization(name="batch_normalization_57")(x)
    re_lu_57 = layers.ReLU(name="re_lu_57")(x)
    p2 = layers.MaxPooling3D((2, 2, 2), strides=(2, 2, 2), name="max_pooling3d_13")(re_lu_57)

    # ── Level 3 Encoder (32^3) ──────────────────────────────────────────────
    x = layers.Conv3D(64, (3, 3, 3), padding="same", name="conv3d_61")(p2)
    x = layers.BatchNormalization(name="batch_normalization_58")(x)
    x = layers.ReLU(name="re_lu_58")(x)
    x = layers.Dropout(0.2, name="dropout_29")(x)
    x = layers.Conv3D(64, (3, 3, 3), padding="same", name="conv3d_62")(x)
    x = layers.BatchNormalization(name="batch_normalization_59")(x)
    re_lu_59 = layers.ReLU(name="re_lu_59")(x)
    p3 = layers.MaxPooling3D((2, 2, 2), strides=(2, 2, 2), name="max_pooling3d_14")(re_lu_59)

    # ── Level 4 Encoder (16^3) ──────────────────────────────────────────────
    x = layers.Conv3D(128, (3, 3, 3), padding="same", name="conv3d_63")(p3)
    x = layers.BatchNormalization(name="batch_normalization_60")(x)
    x = layers.ReLU(name="re_lu_60")(x)
    x = layers.Dropout(0.2, name="dropout_30")(x)
    x = layers.Conv3D(128, (3, 3, 3), padding="same", name="conv3d_64")(x)
    x = layers.BatchNormalization(name="batch_normalization_61")(x)
    re_lu_61 = layers.ReLU(name="re_lu_61")(x)
    p4 = layers.MaxPooling3D((2, 2, 2), strides=(2, 2, 2), name="max_pooling3d_15")(re_lu_61)

    # ── Level 5 Bottleneck (8^3) ─────────────────────────────────────────────
    x = layers.Conv3D(256, (3, 3, 3), padding="same", name="conv3d_65")(p4)
    x = layers.BatchNormalization(name="batch_normalization_62")(x)
    x = layers.ReLU(name="re_lu_62")(x)
    x = layers.Dropout(0.3, name="dropout_31")(x)
    x = layers.Conv3D(256, (3, 3, 3), padding="same", name="conv3d_66")(x)
    x = layers.BatchNormalization(name="batch_normalization_63")(x)
    x = layers.ReLU(name="re_lu_63")(x)

    # ── Level 4 Decoder (16^3) ──────────────────────────────────────────────
    u1 = layers.Conv3DTranspose(128, (2, 2, 2), strides=(2, 2, 2), padding="same", name="conv3d_transpose_12")(x)
    c1 = layers.Concatenate(name="concatenate_12")([re_lu_61, u1])
    x = layers.Conv3D(128, (3, 3, 3), padding="same", name="conv3d_67")(c1)
    x = layers.BatchNormalization(name="batch_normalization_64")(x)
    x = layers.ReLU(name="re_lu_64")(x)
    x = layers.Dropout(0.2, name="dropout_32")(x)
    x = layers.Conv3D(128, (3, 3, 3), padding="same", name="conv3d_68")(x)
    x = layers.BatchNormalization(name="batch_normalization_65")(x)
    x = layers.ReLU(name="re_lu_65")(x)

    # ── Level 3 Decoder (32^3) ──────────────────────────────────────────────
    u2 = layers.Conv3DTranspose(64, (2, 2, 2), strides=(2, 2, 2), padding="same", name="conv3d_transpose_13")(x)
    c2 = layers.Concatenate(name="concatenate_13")([re_lu_59, u2])
    x = layers.Conv3D(64, (3, 3, 3), padding="same", name="conv3d_69")(c2)
    x = layers.BatchNormalization(name="batch_normalization_66")(x)
    x = layers.ReLU(name="re_lu_66")(x)
    x = layers.Dropout(0.2, name="dropout_33")(x)
    x = layers.Conv3D(64, (3, 3, 3), padding="same", name="conv3d_70")(x)
    x = layers.BatchNormalization(name="batch_normalization_67")(x)
    x = layers.ReLU(name="re_lu_67")(x)

    # ── Level 2 Decoder (64^3) ──────────────────────────────────────────────
    u3 = layers.Conv3DTranspose(32, (2, 2, 2), strides=(2, 2, 2), padding="same", name="conv3d_transpose_14")(x)
    c3 = layers.Concatenate(name="concatenate_14")([re_lu_57, u3])
    x = layers.Conv3D(32, (3, 3, 3), padding="same", name="conv3d_71")(c3)
    x = layers.BatchNormalization(name="batch_normalization_68")(x)
    x = layers.ReLU(name="re_lu_68")(x)
    x = layers.Dropout(0.1, name="dropout_34")(x)
    x = layers.Conv3D(32, (3, 3, 3), padding="same", name="conv3d_72")(x)
    x = layers.BatchNormalization(name="batch_normalization_69")(x)
    x = layers.ReLU(name="re_lu_69")(x)

    # ── Level 1 Decoder (128^3) ─────────────────────────────────────────────
    u4 = layers.Conv3DTranspose(16, (2, 2, 2), strides=(2, 2, 2), padding="same", name="conv3d_transpose_15")(x)
    c4 = layers.Concatenate(name="concatenate_15")([re_lu_55, u4])
    x = layers.Conv3D(16, (3, 3, 3), padding="same", name="conv3d_73")(c4)
    x = layers.BatchNormalization(name="batch_normalization_70")(x)
    x = layers.ReLU(name="re_lu_70")(x)
    x = layers.Dropout(0.1, name="dropout_35")(x)
    x = layers.Conv3D(16, (3, 3, 3), padding="same", name="conv3d_74")(x)
    x = layers.BatchNormalization(name="batch_normalization_71")(x)
    x = layers.ReLU(name="re_lu_71")(x)

    # ── Output Classifier (128^3) ────────────────────────────────────────────
    outputs = layers.Conv3D(num_classes, (1, 1, 1), activation="softmax", padding="same", name="conv3d_75")(x)

    model = Model(inputs=inputs, outputs=outputs, name="unet3d")
    return model


if __name__ == "__main__":
    model = build_unet3d()
    model.summary()
