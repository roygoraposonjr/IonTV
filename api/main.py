from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi import Request



from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.templating import Jinja2Templates
import os
import shutil
import subprocess
from typing import List

app = FastAPI(title="Video Streaming API (HLS & DASH)")

# Allow CORS for local development/testing
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static directories for HLS and DASH
app.mount("/static/hls", StaticFiles(directory="static/hls"), name="hls")
app.mount("/static/dash", StaticFiles(directory="static/dash"), name="dash")

# Directory for uploads
UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs("static/hls", exist_ok=True)
os.makedirs("static/dash", exist_ok=True)


# Jinja2 templates setup
templates = Jinja2Templates(directory="templates")

# Serve browse.html template using Jinja2
@app.get("/browse", response_class=HTMLResponse)
async def browse_videos(request: Request):
    return templates.TemplateResponse("browse.html", {"request": request})

# Serve upload.html template using Jinja2
@app.get("/upload", response_class=HTMLResponse)
async def upload_form(request: Request):
    return templates.TemplateResponse("upload.html", {"request": request})

# Upload endpoint
@app.post("/upload")
async def upload_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...)
):
    if not file.filename.lower().endswith((".mp4", ".mov", ".mkv", ".avi")):
        raise HTTPException(status_code=400, detail="Invalid file type.")
    video_name = os.path.splitext(file.filename)[0]
    save_path = os.path.join(UPLOAD_DIR, file.filename)
    with open(save_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    # Convert in background
    background_tasks.add_task(convert_to_hls_dash, save_path, video_name)
    return {"message": "Upload successful. Conversion started.", "video_name": video_name}

def convert_to_hls_dash(video_path: str, video_name: str):
    hls_dir = f"static/hls/{video_name}"
    dash_dir = f"static/dash/{video_name}"
    os.makedirs(hls_dir, exist_ok=True)
    os.makedirs(dash_dir, exist_ok=True)

    resolutions = {
        "1080": "1920x1080",
        "720": "1280x720",
        "480": "854x480",
        "360": "640x360"
    }

    # HLS and DASH for each resolution
    # HLS (multi-resolution in one command, with proper mapping and naming)
    hls_out = f"{hls_dir}/index.m3u8"
    # HLS multi-resolution output (all variants mapped and named, all with audio)
    # 1080p: v:0,a:0 name:1080p
    # 720p:  v:1,a:0 name:720p
    # 480p:  v:2,a:0 name:480p
    # 360p:  v:3,a:0 name:360p
    hls_cmd = [
        "ffmpeg", "-y", "-i", video_path,
        # 1080p (with audio)
        "-map", "0:v:0", "-map", "0:a:0", "-c:v:0", "libx264", "-crf", "22", "-filter:v:0", "scale=w=1920:h=1080", "-b:v:0", "5000k", "-maxrate:v:0", "10000k", "-b:a:0", "192k",
        # 720p (with audio)
        "-map", "0:v:0", "-map", "0:a:0", "-c:v:1", "libx264", "-crf", "22", "-filter:v:1", "scale=w=1280:h=720", "-b:v:1", "3000k", "-maxrate:v:1", "6000k", "-b:a:1", "128k",
        # 480p (with audio)
        "-map", "0:v:0", "-map", "0:a:0", "-c:v:2", "libx264", "-crf", "22", "-filter:v:2", "scale=w=854:h=480", "-b:v:2", "1500k", "-maxrate:v:2", "3000k", "-b:a:2", "96k",
        # 360p (with audio)
        "-map", "0:v:0", "-map", "0:a:0", "-c:v:3", "libx264", "-crf", "22", "-filter:v:3", "scale=w=640:h=360", "-b:v:3", "800k", "-maxrate:v:3", "1600k", "-b:a:3", "64k",
        "-preset", "fast", "-g", "50", "-sc_threshold", "0",
        "-f", "hls", "-hls_time", "10", "-hls_list_size", "0", "-hls_flags", "independent_segments",
        "-hls_segment_filename", f"{hls_dir}/stream_%v_%03d.ts",
        "-master_pl_name", "index.m3u8",
        "-var_stream_map", "v:0,a:0,name:1080p v:1,a:1,name:720p v:2,a:2,name:480p v:3,a:3,name:360p",
        f"{hls_dir}/%v.m3u8"
    ]
    subprocess.run(hls_cmd, check=True)

    # DASH (multi-resolution in one command)
    dash_out = f"{dash_dir}/index.mpd"
    dash_cmd = [
        "ffmpeg", "-y", "-i", video_path,
        # 1080p
        "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=1920:1080", "-b:v:0", "5000k", "-maxrate:v:0", "10000k", "-bufsize:v:0", "20000k",
        # 720p
        "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=1280:720", "-b:v:1", "3000k", "-maxrate:v:1", "6000k", "-bufsize:v:1", "12000k",
        # 480p
        "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=854:480", "-b:v:2", "1500k", "-maxrate:v:2", "3000k", "-bufsize:v:2", "6000k",
        # 360p
        "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=640:360", "-b:v:3", "800k", "-maxrate:v:3", "1600k", "-bufsize:v:3", "3200k",
        "-c:v", "h264", "-c:a", "aac", "-ar", "48000", "-profile:v", "main", "-crf", "20", "-sc_threshold", "0",
        "-g", "48", "-keyint_min", "48",
        "-f", "dash",
        "-seg_duration", "4",
        "-use_timeline", "1",
        "-use_template", "1",
        "-adaptation_sets", "id=0,streams=v id=1,streams=a",
        dash_out
    ]
    subprocess.run(dash_cmd, check=True)

    # # Also generate master playlist for HLS (auto)
    # master_playlist = f"{hls_dir}/index.m3u8"
    # with open(master_playlist, "w") as m3u8:
    #     m3u8.write("#EXTM3U\n")
    #     for res in ["1080", "720", "480", "360"]:
    #         m3u8.write(f'#EXT-X-STREAM-INF:BANDWIDTH={int(res)*1000},RESOLUTION={res}p\n{res}p.m3u8\n')

    # Also generate master manifest for DASH (auto)
    # For simplicity, just point to the highest res (1080p) as default
    # dash_master = f"{dash_dir}/index.mpd"
    # if os.path.exists(f"{dash_dir}/1080p.mpd"):
    #     shutil.copyfile(f"{dash_dir}/1080p.mpd", dash_master)

    # create resolution based mpd files from index.mpd
    for res in ["1080", "720", "480", "360"]:
        src_mpd = f"{dash_dir}/{res}p.mpd"
        if not os.path.exists(src_mpd):
            # copy index.mpd to res based mpd
            shutil.copyfile(dash_out, src_mpd)

@app.get("/videos/hls/{video_name}")
async def get_hls_manifest(video_name: str):
    """Serve HLS .m3u8 manifest file."""
    manifest_path = f"static/hls/{video_name}/index.m3u8"
    if not os.path.exists(manifest_path):
        return {"error": "HLS manifest not found"}
    return FileResponse(manifest_path, media_type="application/vnd.apple.mpegurl")

@app.get("/videos/dash/{video_name}")
async def get_dash_manifest(video_name: str):
    """Serve DASH .mpd manifest file."""
    manifest_path = f"static/dash/{video_name}/index.mpd"
    if not os.path.exists(manifest_path):
        return {"error": "DASH manifest not found"}
    return FileResponse(manifest_path, media_type="application/dash+xml")

@app.get("/videos", response_model=List[str])
async def list_videos():
    """List available videos (by folder name)."""
    hls_videos = os.listdir("static/hls") if os.path.exists("static/hls") else []
    dash_videos = os.listdir("static/dash") if os.path.exists("static/dash") else []
    return list(set(hls_videos) | set(dash_videos))


@app.get("/")
async def root():
    return {"message": "Video Streaming API. Use /upload to upload videos."}