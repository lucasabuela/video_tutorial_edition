# Development image only: Vite serves the code mounted by compose.yaml.
FROM node:22-slim

WORKDIR /app

# Dependencies first, to benefit from layer caching. They are installed for
# Linux: the host's node_modules may contain binaries built for macOS.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# 0.0.0.0: published ports reach the container's network interface, not its loopback.
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
