import yt_dlp

url = "https://www.tiktok.com/@fbfragrances/video/7672310064866250004"

ydl_opts = {
    "outtmpl": "%(id)s.%(ext)s",  # Saves file as <video_id>.mp4
    "format": "best",
}

with yt_dlp.YoutubeDL(ydl_opts) as ydl:
    ydl.download([url])

