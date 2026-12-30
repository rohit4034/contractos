FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY contracts ./contracts
COPY evals ./evals
ENV CONTRACTOS_DB=/data/contractos.db
VOLUME /data
EXPOSE 8080
CMD ["contractos", "--db", "/data/contractos.db", "serve", "--port", "8080"]
