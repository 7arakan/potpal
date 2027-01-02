FROM postgres:17-alpine
RUN apk add --no-cache python3 py3-boto3
COPY backup.py restore_test.py /app/
CMD ["python3", "-u", "/app/backup.py"]
