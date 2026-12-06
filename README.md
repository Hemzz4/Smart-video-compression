# 🎬 Smart Video Compression System (JASPER)

An intelligent, context-aware video compression and analysis suite powered by **FastAPI**, **React (Vite)**, and **FFmpeg**. The system uses deep semantic analysis and keyframe extraction to compress videos while preserving high-perceptual quality and critical information.

---

## Authors

Mallu Harika, Hemamalini, Leepa Sree — VIT Vellore

Associated paper: JASPER-AW (budget-constrained scene-aware video compression with joint CRF and context-token allocation)

---

## ✨ Features

- **🚀 Context-Aware Video Compression**: Intelligent adaptive compression based on scene complexity and visual semantics.
- **🧠 JASPER Framework**:
  - Context extraction and keyframe indexing.
  - Scene segmentation and dynamic CRF optimization.
  - Video Q&A and semantic recovery capabilities.
- **⚡ Dual Source Ingestion**:
  - Direct video uploads (MP4, MKV, MOV, WebM, AVI up to 2GB).
  - YouTube video downloading and automatic processing.
- **📊 Real-time Job Tracking**: WebSocket/polling status updates with job progress metrics.
- **💻 Modern Interactive Dashboard**: Built with React, Vite, and Tailwind CSS.
- **🛠️ Automated Launchers**: Convenient one-click `.bat` scripts for local development.

---

## 🏗️ Architecture

```
├── backend/
│   ├── app/
│   │   ├── api/          # FastAPI routers (upload, process, jasper, video_qa, status)
│   │   ├── jobs/         # Job queue and execution manager
│   │   ├── services/     # FFmpeg pipeline, NVIDIA/Gemini AI integrations, JASPER engine
│   │   └── utils/        # Logger, helper functions
│   └── requirements.txt  # Python backend dependencies
├── experiments/          # Research benchmarking and comparative evaluation suite
│   ├── run_crf_experiment.py       # Fixed-CRF baseline benchmark (PSNR/SSIM evaluation)
│   └── run_jasper_comparison.py    # Fixed-CRF vs. JASPER dual-budget comparison
├── frontend/
│   ├── src/              # React frontend (Vite + Tailwind CSS)
│   └── package.json      # Node.js frontend dependencies
├── storage/              # Local runtime storage (jobs, temp, outputs, keyframes)
├── start_all.bat         # Launch both backend and frontend simultaneously
├── run_backend.bat       # Launch backend standalone
└── run_frontend.bat      # Launch frontend standalone
```

---

## 🧪 Research & Evaluation Experiments

The repository includes research benchmark scripts under `experiments/`:

- **Stage 1 CRF Baseline Benchmark (`experiments/run_crf_experiment.py`)**:
  Performs controlled, repeatable video compression benchmarks using FFmpeg `libx264` across CRF values `[23, 29, 35, 41]`, computing exact per-frame PSNR & SSIM metrics via staged rawvideo reference decoding.

- **JASPER Comparative Evaluation (`experiments/run_jasper_comparison.py`)**:
  Performs multi-video benchmarking comparing single-pass fixed CRF (`23, 26, 28, 30`), size-matched fractional fixed CRF, segmented fixed CRF (same segment boundaries, uniform CRF), JASPER-AW (`0.35, 0.55, 0.75` budget ratios), and ablation runs (`uniform_crf`, `no_tokens`, `no_floor`).

> **Note on data:** `experiments/test_videos/` holds the short clips used for the compression experiments. The two lecture videos used for the question-answering demonstrations in the paper (a PageRank lecture and a Gini-index lecture) are third-party material and are not included in this repository.

### Reproducing the Evaluation

1. **Install FFmpeg with `libvmaf` and `libx264` support**
   - Verify with:
     ```bash
     ffmpeg -filters | grep libvmaf
     ffmpeg -encoders | grep libx264
     ```
   - **Windows**: Download a full build (e.g., `gyan.dev` FFmpeg `full` release) that includes `libvmaf` and `libx264`, extract it, add `bin/` to `PATH`, or configure `FFMPEG_PATH` / `FFPROBE_PATH` in `.env`.
   - **macOS (Homebrew)**: `brew install ffmpeg` (standard Homebrew builds include `--enable-libvmaf` and `--enable-libx264`).
   - **Ubuntu/Debian**: Install a build compiled with `--enable-libvmaf --enable-libx264` (such as John Van Sickle static builds or building from source with `libvmaf-dev`).

2. **Install pinned backend dependencies**
   ```bash
   cd backend
   pip install -r requirements.txt
   cd ..
   ```

3. **Run the multi-video benchmark**
   ```bash
   python experiments/run_jasper_comparison.py --videos-dir experiments/test_videos --repeats 3
   ```
   To test the single-budget Q&A + compression evaluator (`evaluate.py`):
   ```bash
   python experiments/evaluate.py --video-dir experiments/test_videos --budget-ratio 0.55 --token-budgets 200 800 2000
   ```

4. **Expected output files (`experiments/results/`)**
   - `results.csv`: Per-`(video, method)` measurements (size, reduction %, ratio, video bitrate, PSNR, SSIM, VMAF at `n_subsample=1`, encode time mean/std across repeats, estimated vs. measured bytes, estimate error %, budget compliance, `execution_path`, `path_verified`, frame counts, PTS offset & drift, per-segment CRFs/tokens, and size-matched comparison deltas; zero blank/NaN cells).
   - `summary.csv`: Per-method aggregate mean/std across videos, JASPER-AW win/tie/loss counts vs. size-matched Fixed CRF, BD-rate/BD-PSNR/BD-VMAF summaries, and excluded run counts.
   - `excluded_runs.csv`: Explicit log of any failed/excluded `(video, method)` runs with failure reasons.
   - `environment.json`: Captured hardware/software manifest (CPU, RAM GB, OS, FFmpeg, libx264, `libvmaf` model & subsample, preset, repeat count, and repo-relative exact commands).
   - `video_list.csv`: Inventory of discovered test videos with repo-relative paths, resolutions, durations, FPS, audio presence, and file sizes.

---

## 🚀 Quick Start Guide

### 1. Prerequisites

- **Python 3.10+**
- **Node.js 18+** & npm
- **FFmpeg & FFprobe** installed and added to your system `PATH` (or configured in `.env`)

---

### 2. Environment Configuration

Copy `.env.example` to `.env` in the root directory:

```bash
cp .env.example .env
```

Edit `.env` to configure your API keys (optional or as needed):

```env
OPENAI_API_KEY=your_openai_api_key_here
NVIDIA_API_KEY=your_nvidia_api_key_here
GEMINI_API_KEY=your_gemini_api_key_here
GROQ_API_KEY=your_groq_api_key_here

MAX_UPLOAD_SIZE_MB=2000
YOUTUBE_MAX_HEIGHT=1080
ALLOWED_VIDEO_EXTENSIONS=mp4,mkv,mov,webm,avi
FFMPEG_PATH=ffmpeg
FFPROBE_PATH=ffprobe
```

---

### 3. Installation

#### Backend Setup
```bash
cd backend
python -m venv venv
# On Windows:
venv\Scripts\activate
# On macOS/Linux:
source venv/bin/activate

pip install -r requirements.txt
```

#### Frontend Setup
```bash
cd frontend
npm install
```

---

### 4. Running the Application

#### Option A: One-Click Startup (Windows)
Double-click `start_all.bat` or run:
```cmd
start_all.bat
```

#### Option B: Manual Startup

**Backend:**
```bash
cd backend
uvicorn app.main:app --reload --port 8000
```
- API Documentation available at: `http://localhost:8000/docs`

**Frontend:**
```bash
cd frontend
npm run dev
```
- Dashboard available at: `http://localhost:5173`

---

## 📜 License

This project is licensed under the MIT License. See the `LICENSE` file for details.
