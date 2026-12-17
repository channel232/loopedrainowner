
import os
import json
import random
import subprocess
import tempfile
from pathlib import Path
from datetime import datetime

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload, MediaFileUpload


# ======================================================
# SETTINGS
# ======================================================

DRIVE_FOLDER_ID = "1X7ovnZzsox4Wxfx-9gYVe46YZfWPYqZq"

MIN_GB = 1.70
MAX_GB = 1.82
MAX_BYTES = 1_880_000_000

VIDEO_BITRATE = 7_800_000
AUDIO_BITRATE = 192_000

WIDTH = 1920
HEIGHT = 1080
FPS = 30

WORK = Path("/tmp/music_video_factory")
DOWNLOADS = WORK / "downloads"
OUTPUT = WORK / "output"

IMAGE_FORMATS = {
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"
}

AUDIO_FORMATS = {
    ".mp3", ".wav", ".m4a", ".aac",
    ".flac", ".ogg", ".opus", ".wma"
}

DOWNLOADS.mkdir(parents=True, exist_ok=True)
OUTPUT.mkdir(parents=True, exist_ok=True)


# ======================================================
# GOOGLE DRIVE LOGIN
# ======================================================

def connect_drive():

    token = os.environ.get("GOOGLE_TOKEN_JSON")

    if not token:
        raise RuntimeError(
            "Missing GOOGLE_TOKEN_JSON GitHub secret."
        )

    info = json.loads(token)

    credentials = Credentials.from_authorized_user_info(
        info,
        scopes=["https://www.googleapis.com/auth/drive"]
    )

    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())

    if not credentials.valid:
        raise RuntimeError("Google Drive authentication failed.")

    return build(
        "drive",
        "v3",
        credentials=credentials,
        cache_discovery=False
    )


# ======================================================
# FIND ALL IMAGES AND SONGS
# ======================================================

def find_media(service):

    images = []
    songs = []
    page_token = None

    print("\nSCANNING GOOGLE DRIVE...")

    while True:

        response = service.files().list(
            q=f"'{DRIVE_FOLDER_ID}' in parents and trashed=false",
            pageSize=1000,
            pageToken=page_token,
            orderBy="name",
            fields="nextPageToken,files(id,name,mimeType,size)",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True
        ).execute()

        for file in response.get("files", []):

            name = file["name"].lower()
            ext = Path(name).suffix

            if ext in IMAGE_FORMATS:
                images.append(file)

            elif ext in AUDIO_FORMATS:
                songs.append(file)

        page_token = response.get("nextPageToken")

        if not page_token:
            break

    print(f"IMAGES FOUND: {len(images)}")
    print(f"SONGS FOUND: {len(songs)}")

    if not images:
        raise RuntimeError("No images found in your Drive folder.")

    if not songs:
        raise RuntimeError("No audio files found in your Drive folder.")

    return images, songs


# ======================================================
# CREATE OUTPUT FOLDER
# ======================================================

def get_output_folder(service):

    query = (
        f"'{DRIVE_FOLDER_ID}' in parents "
        "and name='OUTPUT' "
        "and mimeType='application/vnd.google-apps.folder' "
        "and trashed=false"
    )

    result = service.files().list(
        q=query,
        fields="files(id,name)",
        pageSize=10
    ).execute()

    folders = result.get("files", [])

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

    return folder["id"]


# ======================================================
# DOWNLOAD MEDIA
# ======================================================

def download_media(service, file, destination):

    print(f"Downloading: {file['name']}")

    request = service.files().get_media(
        fileId=file["id"],
        supportsAllDrives=True
    )

    with open(destination, "wb") as f:

        downloader = MediaIoBaseDownload(
            f,
            request,
            chunksize=8 * 1024 * 1024
        )

        done = False

        while not done:

            status, done = downloader.next_chunk()

            if status:
                print(f"  {int(status.progress() * 100)}%")

    return destination


# ======================================================
# CREATE ONE STATIC IMAGE + ONE LOOPING SONG VIDEO
# ======================================================

def create_video(image_path, song_path, output_path):

    target_gb = random.uniform(MIN_GB, MAX_GB)
    target_bytes = int(target_gb * 1_000_000_000)

    bitrate = VIDEO_BITRATE + AUDIO_BITRATE

    duration = target_bytes * 8 / bitrate

    print("\nVIDEO SETTINGS")
    print(f"Target: {target_gb:.3f} GB")
    print(f"Duration: {duration / 60:.2f} minutes")
    print("One static image. One looping song.")

    for attempt in range(5):

        if output_path.exists():
            output_path.unlink()

        command = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-stats",

            # STATIC IMAGE
            "-loop", "1",
            "-framerate", str(FPS),
            "-i", str(image_path),

            # LOOP SONG FOREVER
            "-stream_loop", "-1",
            "-i", str(song_path),

            "-map", "0:v:0",
            "-map", "1:a:0",

            # VIDEO DURATION
            "-t", str(duration),

            # IMAGE FITS 1080P FRAME
            "-vf",
            f"scale={WIDTH}:{HEIGHT}:"
            "force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
            "format=yuv420p",

            "-r", str(FPS),

            # VIDEO
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-b:v", str(VIDEO_BITRATE),
            "-minrate", str(VIDEO_BITRATE),
            "-maxrate", str(VIDEO_BITRATE),
            "-bufsize", str(VIDEO_BITRATE * 2),
            "-x264-params", "nal-hrd=cbr:filler=1",

            # AUDIO
            "-c:a", "aac",
            "-b:a", str(AUDIO_BITRATE),

            # MP4
            "-movflags", "+faststart",
            str(output_path)
        ]

        print(f"\nRENDERING ATTEMPT {attempt + 1}/5")

        subprocess.run(command, check=True)

        actual_bytes = output_path.stat().st_size
        actual_gb = actual_bytes / 1_000_000_000

        print(f"ACTUAL SIZE: {actual_gb:.3f} GB")

        if actual_bytes <= MAX_BYTES:
            print("SIZE ACCEPTED.")
            return actual_bytes

        # Correct duration using actual output bitrate
        actual_bitrate = actual_bytes * 8 / duration

        duration *= (target_bytes / actual_bytes) * 0.995

    raise RuntimeError(
        "Video could not pass the size safety check."
    )


# ======================================================
# UPLOAD VIDEO TO GOOGLE DRIVE
# ======================================================

def upload_video(service, folder_id, path):

    print("\nUPLOADING VIDEO TO GOOGLE DRIVE...")

    media = MediaFileUpload(
        str(path),
        mimetype="video/mp4",
        resumable=True,
        chunksize=8 * 1024 * 1024
    )

    request = service.files().create(
        body={
            "name": path.name,
            "parents": [folder_id]
        },
        media_body=media,
        fields="id,name,size"
    )

    response = None

    while response is None:

        status, response = request.next_chunk()

        if status:
            print(
                f"UPLOAD: {int(status.progress() * 100)}%"
            )

    print("UPLOADED:", response["name"])

    return response


# ======================================================
# MAIN: PROCESS EVERY SONG
# ======================================================

def main():

    print("\n===================================")
    print("STATIC MUSIC VIDEO FACTORY")
    print("===================================")

    service = connect_drive()

    images, songs = find_media(service)

    output_folder = get_output_folder(service)

    # Pair each song with one image.
    # Reuse images if there are more songs.

    random.shuffle(images)

    print(f"\nTOTAL VIDEOS TO MAKE: {len(songs)}")

    for index, song in enumerate(songs):

        image = images[index % len(images)]

        print("\n===================================")
        print(f"VIDEO {index + 1} / {len(songs)}")
        print("===================================")

        print("IMAGE:", image["name"])
        print("SONG:", song["name"])

        image_path = DOWNLOADS / (
            f"image_{index}{Path(image['name']).suffix}"
        )

        song_path = DOWNLOADS / (
            f"song_{index}{Path(song['name']).suffix}"
        )

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        video_path = OUTPUT / (
            f"Music_Video_{index + 1}_{timestamp}.mp4"
        )

        try:

            download_media(service, image, image_path)

            download_media(service, song, song_path)

            size = create_video(
                image_path,
                song_path,
                video_path
            )

            if size > MAX_BYTES:
                raise RuntimeError("Safety limit exceeded.")

            upload_video(
                service,
                output_folder,
                video_path
            )

            print(f"VIDEO {index + 1} FINISHED!")

        finally:

            # Clean local files before next video.
            for path in [image_path, song_path, video_path]:

                if path.exists():
                    path.unlink()

    print("\n===================================")
    print("ALL VIDEOS COMPLETED!")
    print("CHECK GOOGLE DRIVE / OUTPUT")
    print("===================================")


if __name__ == "__main__":
    main()
