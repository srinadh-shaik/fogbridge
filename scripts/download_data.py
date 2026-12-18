from huggingface_hub import HfApi, hf_hub_download
from config import RAW_DIR

repo = "pjay-in/indian-railways-delays"

api = HfApi()

files = api.list_repo_files(
    repo_id=repo,
    repo_type="dataset"
)

parquet_files = sorted(
    file for file in files
    if file.startswith("data/")
    and file.endswith(".parquet")
)

print("Available files:", len(parquet_files))

for index, file in enumerate(parquet_files, start=1):

    print(f"[{index}/{len(parquet_files)}] {file}")

    hf_hub_download(
        repo_id=repo,
        filename=file,
        repo_type="dataset",
        local_dir=str(RAW_DIR)
    )

print("Download completed successfully!")
