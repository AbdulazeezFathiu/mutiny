# Gemma 4 E2B served by Ollama on CPU, with the weights baked into the image so
# a cold start does not download them. OpenAI-compatible API at /v1.
# Built and run on Google Cloud Run by deploy-model.sh; never run on a laptop
# by the pipeline.
FROM ollama/ollama:latest
ENV OLLAMA_HOST=0.0.0.0:8080 OLLAMA_KEEP_ALIVE=-1 OLLAMA_NUM_PARALLEL=1
RUN (ollama serve &) && sleep 8 && ollama pull gemma4:e2b
EXPOSE 8080
ENTRYPOINT ["ollama", "serve"]
