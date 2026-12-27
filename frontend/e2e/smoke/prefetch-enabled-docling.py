"""Proof-only public Docling asset prefetch. Exact hashes, no tokens or model API."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest, sha256
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile
import tarfile

root = Path(os.environ["ATLAS_DOCLING_ASSETS"]).resolve()
root.mkdir(parents=True, exist_ok=False)
(root / "models" / "EasyOcr").mkdir(parents=True)
(root / "downloads").mkdir()
tasks = []


def hf(repo, rev, folder, files):
    for name, size, digest in files:
        tasks.append((f"https://huggingface.co/{repo}/resolve/{rev}/{name}", root / folder / name, size, digest, None))


hf("ibm-granite/granite-embedding-english-r2", "47ea694b257b703fee9253d75c2b1f2985180498", "tokenizer", [
    ("config.json", 1307, "bc4ad4e8cd50c0069292863117823f665da70bbbdea40fd4ea77d80609ade241"),
    ("special_tokens_map.json", 694, "ea97ecdbcc73713039d8d64dbb05e3689495c96657fbd9a18f5bed381be81049"),
    ("tokenizer.json", 3583228, "6c8aaa9a542084f2457eab775d4eeb51f92a70c0fd9de28d5edb0ddec3c08d30"),
    ("tokenizer_config.json", 20836, "c16f1b07f93d05be753ec0acf8cb511d895a8bdb09669f6b156df81e3f96c2eb"),
])
hf("docling-project/docling-layout-heron", "8f39ad3c0b4c58e9c2d2c84a38465abf757272d8", "models/ds4sd--docling-layout-heron", [
    ("config.json", 3268, "fdea30805ce2f5666b147fca941dcdd27ad468e27d6ed21902207d3da056a97d"),
    ("preprocessor_config.json", 444, "cd38cd59999e7a95d68e487fbe5132df3d4e5c32a0836add57e6126ba0c4eaf1"),
    ("model.safetensors", 171658996, "00333a43451945aaf89db8ca9c0a17e75d1537c17db60fdb91aa95f4c7929e0c"),
])
hf("docling-project/docling-models", "fc0f2d45e2218ea24bce5045f58a389aed16dc23", "models/ds4sd--docling-models", [
    ("model_artifacts/tableformer/accurate/tm_config.json", 7060, "984e122ceb8ccf84d84c9d2882f6f2302a44b4f1e577babd6289892c36f3cffd"),
    ("model_artifacts/tableformer/accurate/tableformer_accurate.safetensors", 212758388, "2a7d6c924b3cd12fb99a09280ca9c33a89c5d60b93253617d2e088c1a40374d9"),
])
hf("Qwen/Qwen3-Embedding-0.6B", "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3", "qwen-0.6b", [
    ("config.json", 727, "b5bf1f51fc45be473a54718cef92448d90a1be001bf9b9a44b8c7f10a19feaa9"),
    ("tokenizer_config.json", 9706, "253153d0738ceb4c668d2eff957714dd2bea0b56de772a9fdccd96cbf517e6a0"),
    ("tokenizer.json", 11423705, "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a"),
    ("model.safetensors", 1191586416, "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd"),
])
hf("Qwen/Qwen3-1.7B-GGUF", "90862c4b9d2787eaed51d12237eafdfe7c5f6077", "qwen-1.7b", [
    ("Qwen3-1.7B-Q8_0.gguf", 1834426016, "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a"),
])
tasks += [
    ("https://github.com/ggml-org/llama.cpp/releases/download/b13735/llama-b13735-bin-ubuntu-x64.tar.gz",
     root / "downloads/llama-cpu.tar.gz", 24846639, "225f8bc8050b5a897390e2d686dff5c61603c1f830351d2c2563855ad09f9dd5", None),
    ("https://www.sec.gov/Archives/edgar/data/51143/000005114326000027/ibmars2025.pdf",
     root / "annual/ibm-2025-full.pdf", 5028636, "82cdf404d244d70ccc7861b61ae8128612115647ac9fc77437514b147e608c92", None),
    ("https://www.rbc.com/investor-relations/_assets-custom/pdf/ar_2025_e.pdf",
     root / "annual/rbc-2025-full.pdf", 13863652, "a0e79381aea04b357ced6ed112c524ef102516631f62fe8860e2e6d0fbcfaecc", None),
    ("https://github.com/JaidedAI/EasyOCR/releases/download/pre-v1.1.6/craft_mlt_25k.zip",
     root / "downloads/craft_mlt_25k.zip", 77251756, "8dc6a1c703a89ed56308ef742d26ebd45c656248cbbbda6e7fe60e569f873e65",
     ("craft_mlt_25k.pth", "4a5efbfb48b4081100544e75e1e2b57f8de3d84f213004b14b85fd4b3748db17")),
    ("https://github.com/JaidedAI/EasyOCR/releases/download/v1.3/latin_g2.zip",
     root / "downloads/latin_g2.zip", 14284936, "29f1920c493378da65a59793fb70e7e190504662b6bed57ab26f4067eb5f3769",
     ("latin_g2.pth", "aaa95be1c4a9cb3496879bed7c520886ce1164f89e026f0c54488394e74e8c55")),
]


def fetch(task):
    url, target, size, digest, extract = task
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--retry", "1",
                    "--max-time", "240", "--max-filesize", str(size), url, "-o", str(target)], check=True)
    with target.open("rb") as stream:
        actual = file_digest(stream, "sha256").hexdigest()
    if target.stat().st_size != size or actual != digest:
        raise RuntimeError(f"Asset mismatch: {target}")
    print("PASS", target.relative_to(root), size, actual, url, flush=True)
    if extract:
        name, digest = extract
        with ZipFile(target) as archive:
            members = [entry for entry in archive.namelist() if Path(entry).name == name and not entry.endswith("/")]
            if len(members) != 1:
                raise RuntimeError(f"OCR member mismatch: {name}")
            raw = archive.read(members[0])
        if sha256(raw).hexdigest() != digest:
            raise RuntimeError(f"OCR hash mismatch: {name}")
        (root / "models" / "EasyOcr" / name).write_bytes(raw)
        print("PASS OCR extract", name, len(raw), digest, flush=True)


print("Prefetch verified public asset bytes", sum(task[2] for task in tasks), flush=True)
with ThreadPoolExecutor(max_workers=3) as pool:
    list(pool.map(fetch, tasks))
print("PASS: all pinned public tokenizer/layout/table/OCR and Qwen asset bytes verified", flush=True)

(root / "llama-cpu").mkdir()
with tarfile.open(root / "downloads/llama-cpu.tar.gz") as archive:
    archive.extractall(root / "llama-cpu", filter="data")
assert (root / "llama-cpu/llama-b13735/llama-server").is_file()
print("PASS: pinned CPU llama.cpp extracted", flush=True)
