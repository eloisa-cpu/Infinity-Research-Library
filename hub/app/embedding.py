"""Meaning-search model, reused from infinity-research-library-v2 (tools/models.py).

BAAI bge-small-en-v1.5 (MIT licence), ONNX int8 build. Same pinned revision and SHA-256 fingerprints as the Research
Library. It runs on this machine: no document text or search leaves it.
"""
import hashlib, os, time, urllib.request

MODEL_ID = "Xenova/bge-small-en-v1.5"
MODEL_REVISION = "ea104dacec62c0de699686887e3f920caeb4f3e3"
MODEL_FILES = {   # path in the model repository -> SHA-256
    "config.json": "fa73f90bf92c8cace1fbcb709626306f2bdbc9ea3e5b5f94b440df9b6aa56350",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "tokenizer_config.json": "9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3",
    "special_tokens_map.json": "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3",
    "onnx/model_quantized.onnx": "6c9c6101a956d62dfb5e7190c538226c0c5bb9cb27b651234b6df063ee7dbfe4",
}
DIM = 384
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "   # bge: added to searches, not to documents
MAX_TOKENS = 384                                                            # title + abstract / opening fits


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _get(url, tries=4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "library-build"}), timeout=120) as r:
                return r.read()
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(5 * (k + 1))


def ensure(dest):
    """Download (once) and verify the model into dest/. Returns dest. Raises on any mismatch."""
    mdir = os.path.join(dest, "models", MODEL_ID)
    for rel, sha in MODEL_FILES.items():
        p = os.path.join(mdir, rel)
        if not (os.path.exists(p) and _sha256(p) == sha):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            data = _get(f"https://huggingface.co/{MODEL_ID}/resolve/{MODEL_REVISION}/{rel}")
            if hashlib.sha256(data).hexdigest() != sha:
                raise RuntimeError(f"model file {rel} does not match its recorded fingerprint; refusing it")
            with open(p, "wb") as fh:
                fh.write(data)
    return dest


class Embedder:
    """bge-small with ONNX Runtime on the CPU: CLS pooling, unit length (same as the browser's transformers.js)."""

    def __init__(self, dest, threads=1):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        mdir = os.path.join(dest, "models", MODEL_ID)
        self.tok = Tokenizer.from_file(os.path.join(mdir, "tokenizer.json"))
        self.tok.enable_truncation(MAX_TOKENS)
        self.tok.no_padding()
        so = ort.SessionOptions(); so.intra_op_num_threads = threads; so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(os.path.join(mdir, "onnx", "model_quantized.onnx"), so, providers=["CPUExecutionProvider"])

    def embed(self, texts, batch=16):
        import numpy as np
        out = []
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))     # similar lengths together: less padding
        res = [None] * len(texts)
        for k in range(0, len(order), batch):
            idx = order[k:k + batch]
            encs = self.tok.encode_batch([texts[i] for i in idx])
            L = max(len(e.ids) for e in encs)
            ids = np.zeros((len(encs), L), np.int64); am = np.zeros_like(ids)
            for r, e in enumerate(encs):
                ids[r, :len(e.ids)] = e.ids; am[r, :len(e.ids)] = 1
            v = self.sess.run(None, {"input_ids": ids, "attention_mask": am, "token_type_ids": np.zeros_like(ids)})[0][:, 0]
            v = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
            for r, i in enumerate(idx):
                res[i] = v[r].astype(np.float32)
        return res
