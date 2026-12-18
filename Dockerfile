FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
COPY --from=ui /ui/dist frontend/dist
RUN useradd --create-home app && mkdir -p runtime && chown -R app runtime data results docs
USER app
EXPOSE 8000
CMD ["python", "-m", "workspace", "serve", "--host", "0.0.0.0"]
