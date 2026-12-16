FROM python:3.12-slim
RUN apt-get update && apt-get install -y ffmpeg
RUN pip install flask flask-cors yt-dlp requests
COPY server.py .
CMD ["python", "server.py"]
