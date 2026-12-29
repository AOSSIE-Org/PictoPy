from __future__ import annotations

import cv2
from app.models.YOLO import YOLO
from app.utils.YOLO import YOLO_util_get_model_path
from app.logging.setup_logging import get_logger

logger = get_logger(__name__)


class ObjectClassifier:
    def __init__(self):
        self.yolo_classifier = YOLO(
            YOLO_util_get_model_path("object"), conf_threshold=0.4, iou_threshold=0.5
        )

    def get_classes_with_scores(
        self, img_path
    ) -> tuple[list[int], dict[int, float]] | None:
        img = cv2.imread(img_path)
        if img is None:
            logger.error(f"Failed to load image: {img_path}")
            return None

        _, scores, class_ids = self.yolo_classifier(img)
        logger.debug(f"Class IDs detected: {class_ids}")
        scores_by_class: dict[int, float] = {}
        parsed_ids: list[int] = []
        for class_id, score in zip(class_ids, scores):
            cid = int(class_id)
            conf = float(score)
            parsed_ids.append(cid)
            if conf > scores_by_class.get(cid, -1.0):
                scores_by_class[cid] = conf
        return parsed_ids, scores_by_class

    def get_classes(self, img_path) -> list[int] | None:
        result = self.get_classes_with_scores(img_path)
        if result is None:
            return None
        return result[0]

    def close(self):
        """
        Close and cleanup the ObjectClassifier.
        """
        if self.yolo_classifier is not None:
            self.yolo_classifier.close()
            self.yolo_classifier = None
