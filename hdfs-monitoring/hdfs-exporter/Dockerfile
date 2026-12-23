FROM python:3.12-alpine
WORKDIR /app
COPY exporter.py .
RUN adduser -D exporter
USER exporter
EXPOSE 9123
CMD ["python", "exporter.py"]
