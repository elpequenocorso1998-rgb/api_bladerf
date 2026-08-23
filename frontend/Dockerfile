# Build multi-etapa: la imagen final solo lleva el servidor standalone de
# Next.js, no todo node_modules.

FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm install

FROM node:22-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# NEXT_PUBLIC_* se incrusta en el bundle en tiempo de BUILD, no de ejecución:
# por eso se pasa como build-arg y no solo como variable de entorno.
# Se deja VACÍA a propósito: sin valor, el cliente deriva la URL del host
# desde el que se sirve la página (ver resolveApiBase en lib/api.ts), y la
# misma imagen sirve tanto en local como accediendo por IP desde otro equipo.
# Solo hay que fijarla si el backend vive en otra máquina o en otro puerto.
ARG NEXT_PUBLIC_API_URL=
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
RUN npm run build

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
RUN addgroup -S nodejs -g 1001 && adduser -S nextjs -u 1001
COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
USER nextjs
EXPOSE 3000
ENV PORT=3000 HOSTNAME=0.0.0.0
CMD ["node", "server.js"]
