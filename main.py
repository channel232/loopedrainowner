
# ============================================================
# LOOPED RAIN OWNER - AUTOMATIC STATIC MUSIC VIDEO GENERATOR
# GitHub + Google Colab + Google Drive + FFmpeg
# ============================================================

import os
import random
import time
import shutil
import subprocess
from datetime import datetime

from google.colab import auth
import google.auth

from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload, MediaFileUpload

# ============================================================
# CONFIGURATION
# ============================================================

DRIVE_FOLDER_ID = "1X7ovnZzsox4Wxfx-9gYVe46YZfWPYqZq"

# One video per run for the initial setup.
# Change to None to process every audio file.
VIDEOS_PER_RUN = 1

# Video size targets (decimal GB)
MIN_TARGET_GB = 1.70
MAX_TARGET_GB = 1.82
HARD_LIMIT_BYTES = 1_880_000_000

# Video settings
WIDTH = 1920
HEIGHT = 1080
FPS = 30

VIDEO_BITRATE = 7_800_000
AUDIO_BITRATE = 192_000

# Supported files
IMAGE_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".webp",
    ".bmp", ".gif", ".tiff"
)

AUDIO_EXTENSIONS = (
    ".mp3", ".wav", ".m4a", ".aac",
    ".flac", ".ogg", ".opus", ".wma"
)

WORK_DIR = "/content/looped_rain_work"
DOWNLOAD_DIR = os.path.join(WORK_DIR, "downloads")
OUTPUT_DIR = os.path.join(WORK_DIR, "rendered")

os.makedirs(DOWNLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)


# ============================================================
# GOOGLE DRIVE CONNECTION
# ============================================================

def connect_drive():

    print("\nConnecting to Google Drive...")

    auth.authenticate_user()

    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/drive"]
    )

    service = build(
        "drive",
        "v3",
        credentials=credentials,
        cache_discovery=False
    )

    print("Google Drive connected!")
    return service


# ============================================================
# FIND FILES AUTOMATICALLY
# ============================================================

def get_drive_files(service):

    print("\nScanning your Google Drive folder...")

    results = []
    page_token = None

    while True:

        response = service.files().list(
            q=f"'{DRIVE_FOLDER_ID}' in parents and trashed=false",
            fields="nextPageToken,files(id,name,mimeType,size)",
            pageSize=1000,
            pageToken=page_token,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True
        ).execute()

        results.extend(response.get("files", []))

        page_token = response.get("nextPageToken")

        if not page_token:
            break

    images = []
    audios = []

    for file in results:

        name = file["name"].lower()

        if name.endswith(IMAGE_EXTENSIONS):
            images.append(file)

        elif name.endswith(AUDIO_EXTENSIONS):
            audios.append(file)

    print(f"Images found: {len(images)}")
    print(f"Audio files found: {len(audios)}")

    if not images:
        raise Exception("No supported images found!")

    if not audios:
        raise Exception("No supported audio files found!")

    return images, audios


# ============================================================
# CREATE OUTPUT FOLDER
# ============================================================

def get_output_folder(service):

    response = service.files().list(
        q=(
            f"'{DRIVE_FOLDER_ID}' in parents "
            "and name='OUTPUT' "
            "and mimeType='application/vnd.google-apps.folder' "
            "and trashed=false"
        ),
        fields="files(id,name)",
        pageSize=10
    ).execute()

    folders = response.get("files", [])

    if folders:
        return folders[0]["id"]

    folder = service.files().create(
        body={
            "name": "OUTPUT",
            "mimeType": "application/vnd.google-apps.folder",
            "parents": [DRIVE_FOLDER_ID]
        },
        fields="id"
    ).execute()

    print("Created OUTPUT folder in Google Drive.")

    return folder["id"]


# ============================================================
# DOWNLOAD MEDIA FROM DRIVE
# ============================================================

def download_file(service, file, destination):

    print(f"\nDownloading: {file['name']}")

    request = service.files().get_media(
        fileId=file["id"],
        supportsAllDrives=True
    )

    with open(destination, "wb") as output:

        downloader = MediaIoBaseDownload(
            output,
            request,
            chunksize=16 * 1024 * 1024
        )

        done = False

        while not done:

            status, done = downloader.next_chunk()

            if status:
                print(f"Download: {int(status.progress() * 100)}%")

    return destination


# ============================================================
# INSTALL FFMPEG
# ============================================================

def install_ffmpeg():

    if shutil.which("ffmpeg"):
        print("FFmpeg already installed.")
        return

    print("\nInstalling FFmpeg...")

    subprocess.run(
        ["apt-get", "update", "-qq"],
        check=True
    )

    subprocess.run(
        ["apt-get", "install", "-y", "-qq", "ffmpeg"],
        check=True
    )

    print("FFmpeg installed!")


# ============================================================
# VIDEO RENDERING
# ============================================================

def render_video(image_path, audio_path, output_path):

    target_gb = random.uniform(
        MIN_TARGET_GB,
        MAX_TARGET_GB
    )

    target_bytes = int(target_gb * 1_000_000_000)

    total_bitrate = VIDEO_BITRATE + AUDIO_BITRATE

    # Leave a small margin for MP4 container overhead.
    duration = (
        target_bytes * 8 / total_bitrate
    ) * 0.975

    print("\n================================")
    print("VIDEO RENDERING")
    print("================================")

    print(f"Target size: {target_gb:.2f} GB")
    print(f"Estimated duration: {duration / 60:.2f} minutes")

    for attempt in range(4):

        if os.path.exists(output_path):
            os.remove(output_path)

        command = [

            "ffmpeg", "-y",
            "-hide_banner",
            "-loglevel", "warning",
            "-stats",

            # One static image
            "-loop", "1",
            "-framerate", str(FPS),
            "-i", image_path,

            # Infinite audio loop
            "-stream_loop", "-1",
            "-i", audio_path,

            "-map", "0:v:0",
            "-map", "1:a:0",

            "-t", str(duration),

            # 1080p output
            "-vf",
            f"scale={WIDTH}:{HEIGHT}:"
            "force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
            "format=yuv420p",

            "-r", str(FPS),

            # H.264
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-b:v", str(VIDEO_BITRATE),
            "-minrate", str(VIDEO_BITRATE),
            "-maxrate", str(VIDEO_BITRATE),
            "-bufsize", str(VIDEO_BITRATE * 2),
            "-x264-params", "nal-hrd=cbr:filler=1",

            # AAC audio
            "-c:a", "aac",
            "-b:a", str(AUDIO_BITRATE),

            # MP4
            "-movflags", "+faststart",
            output_path
        ]

        print(f"\nRendering attempt {attempt + 1}/4...")

        subprocess.run(command, check=True)

        actual_bytes = os.path.getsize(output_path)

        actual_gb = actual_bytes / 1_000_000_000

        print(f"Rendered size: {actual_gb:.3f} GB")

        if actual_bytes <= HARD_LIMIT_BYTES:

            print("File size accepted!")
            return actual_bytes

        print("File too large. Reducing duration.")

        duration *= 0.96

    raise Exception(
        "Could not produce a video below the safety limit."
    )


# ============================================================
# UPLOAD FINISHED VIDEO TO GOOGLE DRIVE
# ============================================================

def upload_video(service, output_folder_id, video_path):

    filename = os.path.basename(video_path)

    print("\nUploading finished video to Google Drive...")

    media = MediaFileUpload(
        video_path,
        mimetype="video/mp4",
        resumable=True,
        chunksize=64 * 1024 * 1024
    )

    request = service.files().create(
        body={
            "name": filename,
            "parents": [output_folder_id]
        },
        media_body=media,
        fields="id,name,size"
    )

    response = None

    while response is None:

        status, response = request.next_chunk()

        if status:

            print(
                f"Upload progress: "
                f"{int(status.progress() * 100)}%"
            )

    print("\nUPLOAD COMPLETE!")
    print("Google Drive file:", response["name"])
    print("File ID:", response["id"])

    return response


# ============================================================
# MAIN AUTOMATION
# ============================================================

def main():

    print("\n")
    print("==========================================")
    print(" LOOPED RAIN OWNER - VIDEO FACTORY")
    print("==========================================")

    install_ffmpeg()

    service = connect_drive()

    images, audios = get_drive_files(service)

    output_folder_id = get_output_folder(service)

    # Choose jobs
    if VIDEOS_PER_RUN is None:

        jobs = [
            (random.choice(images), audio)
            for audio in audios
        ]

    else:

        all_pairs = [
            (image, audio)
            for image in images
            for audio in audios
        ]

        random.shuffle(all_pairs)

        jobs = all_pairs[:VIDEOS_PER_RUN]

    print(f"\nVideos scheduled: {len(jobs)}")

    for index, (image, audio) in enumerate(jobs, 1):

        print("\n")
        print("==========================================")
        print(f" VIDEO {index}/{len(jobs)}")
        print("==========================================")

        print("Selected image:", image["name"])
        print("Selected audio:", audio["name"])

        image_path = os.path.join(
            DOWNLOAD_DIR,
            f"image_{index}{os.path.splitext(image['name'])[1]}"
        )

        audio_path = os.path.join(
            DOWNLOAD_DIR,
            f"audio_{index}{os.path.splitext(audio['name'])[1]}"
        )

        download_file(service, image, image_path)

        download_file(service, audio, audio_path)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        output_name = (
            f"LoopedVideo_{timestamp}_{index}.mp4"
        )

        output_path = os.path.join(
            OUTPUT_DIR,
            output_name
        )

        actual_bytes = render_video(
            image_path,
            audio_path,
            output_path
        )

        # Final hard check before upload
        if actual_bytes >= HARD_LIMIT_BYTES:
            raise Exception("Safety check failed. Upload cancelled.")

        upload_video(
            service,
            output_folder_id,
            output_path
        )

        print("\nVIDEO SUCCESSFULLY COMPLETED!")

        # Clean temporary files
        for path in [image_path, audio_path, output_path]:

            if os.path.exists(path):
                os.remove(path)

    print("\n")
    print("==========================================")
    print(" ALL REQUESTED VIDEOS COMPLETED!")
    print(" CHECK YOUR GOOGLE DRIVE / OUTPUT")
    print("==========================================")


# ============================================================
# START
# ============================================================

if __name__ == "__main__":
    main()
