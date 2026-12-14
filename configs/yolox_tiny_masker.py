#!/usr/bin/env python3
# -*- coding:utf-8 -*-
"""Custom YOLOX-Tiny @ 640x640 experiment for UI screenshot avatar & username masking."""

import os
from yolox.exp import Exp as MyExp


class Exp(MyExp):
    def __init__(self):
        super().__init__()
        # YOLOX-Tiny architecture
        self.depth = 0.33
        self.width = 0.375

        # 2-class privacy masking: 0=avatar, 1=username
        self.num_classes = 2

        # Upgrade default 416x416 -> 640x640 so small UI usernames stay legible
        self.input_size = (640, 640)
        self.test_size = (640, 640)
        self.multiscale_range = 2  # 576..704 in steps of 32 (faster + preserves UI text legibility)

        # UI-safe augmentations: preserve left-to-right text & layout priors
        self.flip_prob = 0.0
        self.degrees = 0.0
        self.shear = 0.0
        self.perspective = 0.0
        self.translate = 0.1
        self.mosaic_prob = 0.6
        self.mosaic_scale = (0.6, 1.4)
        self.enable_mixup = False
        self.mixup_prob = 0.0
        self.hsv_prob = 0.5  # light color jitter for app theme diversity

        # Dataset paths (COCO format under data/coco)
        self.data_dir = os.environ.get("MASKER_DATA_DIR", "data/coco")
        self.train_ann = "instances_train.json"
        self.val_ann = "instances_val.json"

        # Training schedule (30 epochs v2 with hard-negative enrichment, last 8 epochs no-mosaic polish)
        self.max_epoch = int(os.environ.get("MASKER_MAX_EPOCH", "30"))
        self.no_aug_epochs = 8
        self.warmup_epochs = 3
        self.eval_interval = 5
        self.print_interval = 10
        self.data_num_workers = 4
        self.save_history_ckpt = False

        # Privacy-first recall bias at evaluation / inference
        self.test_conf = 0.25
        self.nmsthre = 0.45

        self.exp_name = os.path.split(os.path.realpath(__file__))[1].split(".")[0]
