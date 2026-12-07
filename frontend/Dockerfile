FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# next.config rewrites are resolved at build time, so the backend URL must be set here
ARG BACKEND_HTTP_URL=http://backend:8000
ENV BACKEND_HTTP_URL=$BACKEND_HTTP_URL
RUN npm run build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build /app ./
EXPOSE 3000
CMD ["npm", "start"]
