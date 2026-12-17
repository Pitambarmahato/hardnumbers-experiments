FROM node:26-alpine
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --omit=dev && npm ls --all > /app/npm-ls.txt
COPY server.js .
CMD ["node", "server.js"]
