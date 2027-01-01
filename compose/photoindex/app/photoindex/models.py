"""The networks, chosen by the benchmark of 2026-12-26 (README.md):
SSCD (copy detection), SCRFD-10G (face detection) and ArcFace R50 (face
recognition), the last two from InsightFace's buffalo_l, as Immich uses; and
SigLIP 2 (base, 256 px) for what a picture shows (where a photo was taken, by
its look: lookalike.py), chosen 2026-12-31 over GeoCLIP on the library itself.

They live in /config/models and are checked against their SHA-256 before
use: a wrong or damaged file is refused, never half-used."""

import hashlib
import os

import cv2
import numpy as np
import onnxruntime as ort

FILES = {
    "sscd": ("sscd_disc_mixup.onnx", os.environ.get("PHOTOINDEX_SHA_SSCD", "")),
    "detector": ("buffalo_l/detection.onnx", os.environ.get("PHOTOINDEX_SHA_DETECTOR", "")),
    "recogniser": ("buffalo_l/recognition.onnx", os.environ.get("PHOTOINDEX_SHA_RECOGNISER", "")),
    "looks": ("siglip2_base_256_vision.onnx", os.environ.get("PHOTOINDEX_SHA_LOOKS", "")),
    "words": ("siglip2_base_256_text.onnx", os.environ.get("PHOTOINDEX_SHA_WORDS", "")),
    "tokenizer": ("siglip2_tokenizer.json", os.environ.get("PHOTOINDEX_SHA_TOKENIZER", "")),
}
ARCFACE = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655],
                    [70.7299, 92.2041]], dtype=np.float32)
MEAN, STD = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)


class Missing(RuntimeError):
    pass


def path_of(folder, key):
    name, expected = FILES[key]
    path = os.path.join(folder, name)
    if not os.path.isfile(path):
        raise Missing(f"model {name} is not in {folder}")
    if expected:
        digest = hashlib.sha256()
        with open(path, "rb") as file:
            for chunk in iter(lambda: file.read(1 << 20), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise Missing(f"model {name} does not match its SHA-256")
    return path


def session(path, threads):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    return ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])


class Copies:
    """SSCD: a 512-number description of a picture; the same picture edited
    (resized, re-encoded, cropped, turned, brighter) stays close."""

    def __init__(self, folder, threads=4):
        self.session = session(path_of(folder, "sscd"), threads)

    def describe(self, image):
        width, height = image.size
        scale = 288 / min(width, height)
        resized = image.resize((max(1, round(width * scale)), max(1, round(height * scale))), resample=2)
        x = (np.asarray(resized, np.float32) / 255 - MEAN) / STD
        x = x.transpose(2, 0, 1)[None]
        vector = self.session.run(None, {"image": x})[0][0]
        return (vector / np.linalg.norm(vector)).astype(np.float32)


class Looks:
    """SigLIP 2's picture half (google/siglip2-base-patch16-256, exported to ONNX: the same numbers as the
    original to 0.99999): 768 numbers saying what a picture shows; the same place seen twice stays close, even
    from another side or another year."""

    SIZE = 256

    def __init__(self, folder, threads=4):
        self.session = session(path_of(folder, "looks"), threads)

    def describe(self, images):
        """[PIL image] -> float32 [n, 768], each of length 1."""
        x = np.stack([np.asarray(i.convert("RGB").resize((self.SIZE, self.SIZE), resample=2), np.float32) for i in images])
        x = ((x / 255 - 0.5) / 0.5).transpose(0, 3, 1, 2)
        vectors = self.session.run(None, {"pixels": np.ascontiguousarray(x)})[0]
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(np.float32)


class Words:
    """SigLIP 2's text half (the same model, exported to ONNX 2027-01-01: the same numbers as the original to
    0.99999994): 768 numbers for a few words, close to those of the pictures they describe (Looks). Its
    tokenizer is the model's own (Gemma's, 256,000 pieces), read with tokenizers; 64 pieces at most."""

    LENGTH = 64

    def __init__(self, folder, threads=2):
        from tokenizers import Tokenizer
        self.tokenizer = Tokenizer.from_file(path_of(folder, "tokenizer"))
        self.tokenizer.enable_truncation(self.LENGTH)
        self.tokenizer.enable_padding(length=self.LENGTH, pad_id=0)
        self.session = session(path_of(folder, "words"), threads)

    def describe(self, texts):
        """[str] -> float32 [n, 768], each of length 1."""
        ids = np.array([e.ids for e in self.tokenizer.encode_batch(list(texts))], np.int64)
        vectors = self.session.run(None, {"input_ids": ids})[0]
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(np.float32)


class Faces:
    """SCRFD-10G finds faces and their 5 landmarks; ArcFace R50 describes
    each face with 512 numbers, close for the same person."""

    def __init__(self, folder, threads=4, size=640, threshold=0.5, min_px=20):
        self.detector = session(path_of(folder, "detector"), threads)
        self.recogniser = session(path_of(folder, "recogniser"), threads)
        self.detector_input = self.detector.get_inputs()[0].name
        self.recogniser_input = self.recogniser.get_inputs()[0].name
        self.size, self.threshold, self.min_px = size, threshold, min_px

    def find(self, image):
        """[{box, landmarks (both 0-1 of the picture), score, size_px, vector}]"""
        rgb = np.asarray(image)
        bgr = rgb[:, :, ::-1].copy()
        height, width = bgr.shape[:2]
        found = []
        for box, points, score in self._detect(bgr):
            size = min(box[2] - box[0], box[3] - box[1])
            if size < self.min_px:
                continue
            found.append({
                "box": [float(box[0] / width), float(box[1] / height), float(box[2] / width), float(box[3] / height)],
                "landmarks": [[float(x / width), float(y / height)] for x, y in points],
                "score": score, "size_px": int(size), "vector": self._describe(bgr, points)})
        return found

    def _detect(self, bgr, threshold=None):
        threshold = self.threshold if threshold is None else threshold
        height, width = bgr.shape[:2]
        scale = self.size / max(height, width)
        h, w = int(height * scale), int(width * scale)
        canvas = np.zeros((self.size, self.size, 3), np.uint8)
        canvas[:h, :w] = cv2.resize(bgr, (w, h))
        blob = cv2.dnn.blobFromImage(canvas, 1 / 128, (self.size, self.size), (127.5, 127.5, 127.5), swapRB=True)
        out = self.detector.run(None, {self.detector_input: blob})
        boxes, points, scores = [], [], []
        for i, stride in enumerate((8, 16, 32)):
            score, box, kps = out[i][:, 0], out[i + 3], out[i + 6]
            cells = self.size // stride
            centres = np.stack(np.mgrid[:cells, :cells][::-1], axis=-1).astype(np.float32).reshape(-1, 2) * stride
            centres = np.repeat(centres, 2, axis=0)
            keep = score >= threshold
            c, b, k = centres[keep], box[keep] * stride, kps[keep] * stride
            boxes.append(np.hstack([c - b[:, :2], c + b[:, 2:]]))
            points.append(c[:, None, :] + k.reshape(-1, 5, 2))
            scores.append(score[keep])
        boxes, points, scores = np.vstack(boxes) / scale, np.vstack(points) / scale, np.hstack(scores)
        if not len(scores):
            return []
        rects = np.hstack([boxes[:, :2], boxes[:, 2:] - boxes[:, :2]]).tolist()
        keep = np.array(cv2.dnn.NMSBoxes(rects, scores.tolist(), threshold, 0.4)).ravel().astype(int)
        return [(boxes[i], points[i], float(scores[i])) for i in keep]

    def _describe(self, bgr, points):
        matrix, _ = cv2.estimateAffinePartial2D(np.asarray(points, np.float32), ARCFACE, method=cv2.LMEDS)
        crop = cv2.warpAffine(bgr, matrix, (112, 112), borderValue=0)
        blob = cv2.dnn.blobFromImage(crop, 1 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
        vector = self.recogniser.run(None, {self.recogniser_input: blob})[0][0]
        return (vector / np.linalg.norm(vector)).astype(np.float32)
