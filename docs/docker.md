# JARVIS in Docker

Docker runs a program together with everything it needs in a closed box, a container. That makes JARVIS run the same way on any computer or server. On your own Windows laptop you do not need it: the [normal installation](../README.md#set-up) needs less memory and is faster to start.

You need [Docker](https://docs.docker.com/get-started/get-docker/), at least 12 GB of free disk space (the Ollama container alone is a download of about 3.5 GB) and 5 GB of free memory. Run all commands in the folder of JARVIS.

## First start

1. Build the container of JARVIS:

   ```bash
   docker compose build
   ```

2. Set a password. Inside a container JARVIS can be reached from outside of it, so it does not start without one:

   ```bash
   docker compose run --rm --no-deps jarvis python scripts/set_password.py
   ```

3. Start JARVIS and Ollama:

   ```bash
   docker compose up -d
   ```

4. Download the AI model (2.5 GB, once), and the small one that searches in your documents (67 MB):

   ```bash
   docker compose exec ollama ollama pull qwen3:4b
   docker compose exec ollama ollama pull snowflake-arctic-embed:s
   ```

5. Open <http://127.0.0.1:8000> and sign in.

To speak to JARVIS, also download the speech model (482 MB, once):

```bash
docker compose run --rm --no-deps jarvis python scripts/get_speech_model.py
```

## Settings

The container reads the same `.env` file as the normal installation. Two more lines are useful here:

```ini
# Your time zone. Without it, "tomorrow at 3 pm" means 3 pm in London in winter.
TZ=Asia/Kolkata
# Use the Ollama that already runs on this computer (Docker Desktop on Windows or macOS).
DOCKER_OLLAMA_URL=http://host.docker.internal:11434
```

With the second line, start only JARVIS: `docker compose up -d jarvis`.

## Good to know

| Question | Answer |
| --- | --- |
| Where is my data? | In the Docker volume `jarvis_data`. It stays when you stop, update or delete the container. `docker compose down --volumes` deletes it for good |
| How do I update? | `git pull`, then `docker compose build --pull`, then `docker compose up -d` |
| What does the log say? | `docker compose logs jarvis` |
| How do I stop it? | `docker compose down` |
| Can I use a graphics card? | Yes, see [Ollama's guide](https://docs.ollama.com/docker) and add the setting to the `ollama` service |

## How it is protected

JARVIS does not run as an administrator in its container. It can write into its two volumes and nowhere else. Only your own computer can reach it, because of the `127.0.0.1` in `compose.yaml`. Do not remove that: Docker would open the port to the whole network. For your phone or a server, use [Tailscale](../README.md#use-jarvis-on-your-phone) in front of it.

## What was tested

After every push, GitHub builds the container and checks it from outside ([container_check.py](../tests/container_check.py)): it does not start without a password, answers after signing in, keeps its data after a restart, and cannot change its own files. A small pretend Ollama takes the place of the real one there. The container with the real AI model was not tested.
