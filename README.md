# POD5 Fast Extract

Minimal CLI to build a `read_id → file` map and extract reads with `pod5 filter`.

POD5 is Oxford Nanopore’s officially endorsed format for raw signal data. Unlike some other formats, `POD5` doesn’t support fast random access by read ID—tools typically need to stream whole files to find matches. If you want to produce a new POD5 that contains only a specified set of reads (by read ID), scanning an entire run can be slow. This script speeds things up by first building a lightweight map from read_id → source `.pod5` for your run. With that map in hand, it invokes ONT’s `pod5 filter` only on the files that actually contain your target reads, avoiding unnecessary scans across the full dataset.

---

## 1) Clone the repository, and create and activate the Conda environment

### Cloning

```bash
git clone https://github.com/Cuypers-Wim/pod5_fast_extract.git 
```

### Environment

```bash
conda env create -f environment.yml
conda activate pod5_fast_extract
```

> The environment installs Python and the `pod5` package (which provides both the Python API and the `pod5` CLI tools).

Verify:
```bash
pod5 --help
python -c "import pod5, sys; print('pod5 ok, python', sys.version)"
```

---

## 2) Usage

### Build the map (read_id → file)

```bash
pod5_dir="/path/to/run_dir"
pod5_dir="./data/"
python pod5_fast_extract.py build "$pod5_dir" --out-map read_to_file.json
```

- Scans all `*.pod5` under the given directories (recursively).
- Writes a JSON dictionary mapping each `read_id` to the first file that contains it.

### Filter using an existing map

Run the command below to perform the filtering. The `ids.txt` file is a plain text file listing the read IDs to extract, one per line.

```bash
python pod5_fast_extract.py filter --map read_to_file.json --ids ids.txt --out-dir subsets --chunk-size 4000 --dry-run
```
- `ids.txt` should have **one read ID per line**.
- `--dry-run` prints the commands it would run. Remove it to execute for real.
- Output files will be written into `./subsets` (create if missing). If a source file has many matching IDs and you use `--chunk-size`, the outputs are split as `*.filtered.partN.pod5`.

### Filter by building the map on the fly (no separate map file)

```bash
pod5_dir="/path/to/run_dir"
pod5_dir="./data/"

python pod5_fast_extract.py filter "$pod5_dir" --ids ids.txt --out-dir subsets --chunk-size 4000 --dry-run
```
- This scans the run directory, builds the map in-memory, then filters.

---

## 3) Options you might tweak

- `--chunk-size`: Number of IDs sent to **one** `pod5 filter` call per source file (default `4000`). Larger chunks → fewer subprocesses, larger outputs. You can set a very large value to effectively avoid chunking.
- `--keep-ids-files`: Keep the temporary `*.ids.txt` files that are created for each chunk (useful for debugging).
- `--out-dir`: Where to write the filtered `.pod5` files (default `subsets`).

---

## 4) Notes

- If some requested IDs are **not** present in the map, the script prints a summary like `[plan] 123 target IDs were not found in the index.`
- Performance is dominated by I/O. Using local SSD storage and limiting the number of input files helps. (Merging many tiny `.pod5` files before filtering generally speeds things up.)

---

## 5) Troubleshooting

- **`pod5: command not found`** — Make sure you're inside the `pod5_fast_extract` environment (`conda activate pod5_fast_extract`). The `pod5` CLI is installed by the Python package in this environment.
- **ImportError for `pod5`** — Same as above; check activation. If still failing, try `python -m pip install --upgrade pod5` inside the environment.
- **Permission errors writing outputs** — Ensure `--out-dir` is writable.
