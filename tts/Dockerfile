# Сервис речи для кнопки «Прослушать» (флаг assistant_voice). Голоса монтируются в /voices.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends lame && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir piper-tts==1.9.0
WORKDIR /app
COPY server.py /app/server.py
EXPOSE 8010
CMD ["python", "server.py"]
