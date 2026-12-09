import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
UPSTREAM_DIR = Path(__file__).resolve().parent / "whitebox_upstream"
sys.path.insert(0, str(UPSTREAM_DIR))

import cv2
import numpy as np
import tensorflow as tf

import guided_filter
import network
from cartoonize import resize_crop


def prepare(input_path, output_path, model_path):
    input_photo = tf.placeholder(tf.float32, [1, None, None, 3])
    network_out = network.unet_generator(input_photo)
    final_out = guided_filter.guided_filter(input_photo, network_out, r=1, eps=5e-3)
    all_vars = tf.trainable_variables()
    gene_vars = [var for var in all_vars if "generator" in var.name]
    saver = tf.train.Saver(var_list=gene_vars)
    config = tf.ConfigProto()
    config.gpu_options.allow_growth = True

    image = cv2.imread(str(input_path))
    image = resize_crop(image)
    batch_image = image.astype(np.float32) / 127.5 - 1
    batch_image = np.expand_dims(batch_image, axis=0)
    with tf.Session(config=config) as session:
        session.run(tf.global_variables_initializer())
        saver.restore(session, tf.train.latest_checkpoint(str(model_path)))
        raw, filtered = session.run([network_out, final_out], feed_dict={input_photo: batch_image})
    np.savez(str(output_path), raw=np.squeeze(raw), filtered=np.squeeze(filtered))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("model", type=Path)
    arguments = parser.parse_args()
    prepare(arguments.input, arguments.output, arguments.model)
