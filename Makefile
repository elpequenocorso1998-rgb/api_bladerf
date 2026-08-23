# receptorFM — orquestación de backend (host) + frontend (Docker)
#
# El backend NO va en Docker: necesita acceso USB a la BladeRF, y pasar el
# dispositivo a un contenedor se rompe cada vez que la placa se reenumera.

SHELL := /bin/bash
.DEFAULT_GOAL := help

BACKEND_DIR  := bladerf-control-center
FRONTEND_DIR := frontend
PID_FILE     := .backend.pid
LOG_FILE     := .backend.log

# Parámetros de radio (se pueden sobreescribir: make run SDR_FREQ_MHZ=100.4)
SDR_BACKEND     ?= bladerf
SDR_FREQ_MHZ    ?= 94.9
SDR_SAMPLE_RATE ?= 2000000
SDR_RX_GAIN     ?= 45
SDR_PORT        ?= 5000

export SDR_BACKEND SDR_FREQ_MHZ SDR_SAMPLE_RATE SDR_RX_GAIN SDR_PORT

.PHONY: help run stop restart backend frontend logs test test-hw check clean install status

help: ## Muestra esta ayuda
	@echo "receptorFM — objetivos disponibles:"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "Variables: SDR_FREQ_MHZ=$(SDR_FREQ_MHZ) SDR_SAMPLE_RATE=$(SDR_SAMPLE_RATE) SDR_RX_GAIN=$(SDR_RX_GAIN)"

run: check backend frontend ## Levanta todo (backend en el host + frontend en Docker)
	@echo ""
	@echo "  ✓ Backend   http://localhost:$(SDR_PORT)      (dashboard clásico)"
	@echo "  ✓ Swagger   http://localhost:$(SDR_PORT)/apidocs/"
	@echo "  ✓ Frontend  http://localhost:3000            (Next.js)"
	@echo ""
	@echo "  Logs del backend:  make logs"
	@echo "  Parar todo:        make stop"

backend: ## Arranca solo el backend (en segundo plano)
	@if [ -f $(PID_FILE) ] && kill -0 $$(cat $(PID_FILE)) 2>/dev/null; then \
		echo "→ El backend ya está corriendo (PID $$(cat $(PID_FILE)))"; \
	else \
		echo "→ Arrancando backend en el host (USB necesita acceso directo)..."; \
		cd $(BACKEND_DIR) && (nohup python app.py > ../$(LOG_FILE) 2>&1 & echo $$! > ../$(PID_FILE)); \
		for i in $$(seq 1 30); do \
			if curl -sf http://localhost:$(SDR_PORT)/api/health >/dev/null 2>&1; then \
				echo "  backend listo en :$(SDR_PORT)"; exit 0; \
			fi; sleep 1; \
		done; \
		echo "  ✗ el backend no respondió en 30 s — mira $(LOG_FILE)"; exit 1; \
	fi

frontend: ## Construye y levanta el frontend en Docker
	@echo "→ Levantando frontend (Docker)..."
	@docker compose up -d --build
	@echo "  frontend listo en :3000"

# Fallback de urgencia: si no existe el PID_FILE, pkill -x python mata CUALQUIER proceso propio llamado exactamente "python".
stop: ## Para backend y frontend
	@echo "→ Parando frontend..."
	@docker compose down 2>/dev/null || true
	@if [ -f $(PID_FILE) ]; then \
		echo "→ Parando backend (PID $$(cat $(PID_FILE)))..."; \
		kill $$(cat $(PID_FILE)) 2>/dev/null || true; rm -f $(PID_FILE); \
	else \
		pkill -x python 2>/dev/null || true; \
	fi
	@echo "  todo parado"

restart: stop run ## Reinicia todo

logs: ## Sigue el log del backend
	@tail -f $(LOG_FILE)

status: ## Estado de backend y frontend
	@printf "backend:  "; curl -sf http://localhost:$(SDR_PORT)/api/health >/dev/null 2>&1 \
		&& echo "arriba (:$(SDR_PORT))" || echo "parado"
	@printf "frontend: "; curl -sf http://localhost:3000 >/dev/null 2>&1 \
		&& echo "arriba (:3000)" || echo "parado"

# check: el script sale con 2 si BladeRF() lanza NoDevError (placa ausente O en
# uso por otro proceso) y ese caso se desambigua abajo con lsusb. Se usa
# excepthook en vez de try/except porque la receta es un one-liner unido con ';'.
check: ## Comprueba que la BladeRF está en USB 3.0
	@python -c "import bladerf" 2>/dev/null || { echo "✗ falta el paquete 'bladerf' (pip install bladerf)"; exit 1; }
	@python -c "\
import bladerf, sys;\
from bladerf._bladerf import NoDevError;\
sys.excepthook = lambda t, v, tb: sys.exit(2 if t is NoDevError else 1);\
b = bladerf.BladeRF();\
speed = str(b.get_device_speed());\
b.close();\
print('  BladeRF detectada:', speed);\
sys.exit(0) if 'Super' in speed else (print('  ✗ está en USB 2.0: el streaming fallará. Cambia de cable Y de puerto.'), sys.exit(1))\
" || { rc=$$?; \
		if [ $$rc -eq 2 ] && lsusb 2>/dev/null | grep -q 2cf0:5250; then \
			echo "  placa detectada en USB pero en uso por otro proceso (¿backend antiguo?); no es un fallo de hardware"; \
		else \
			echo "  (sin placa: usa SDR_BACKEND=simulated)"; \
		fi; \
		exit 0; }

install: ## Instala dependencias de backend y frontend
	pip install -r $(BACKEND_DIR)/requirements.txt
	cd $(FRONTEND_DIR) && npm install

# Los targets de test fuerzan SDR_BACKEND=simulated A PESAPE del export de
# arriba: test_api.py corre contra el backend simulado por diseño (su propio
# setdefault lo pediría, pero el export global lo anulaba y la prueba intentaba
# abrir la placa real al importar `app`). Los tests de hardware abren la
# BladeRF directamente, sin leer la variable.
test: ## Tests que no necesitan la placa
	cd $(BACKEND_DIR) && SDR_BACKEND=simulated python -m pytest -m "not hardware" -q

test-hw: ## Tests contra la BladeRF real
	cd $(BACKEND_DIR) && SDR_BACKEND=simulated python -m pytest -m hardware -v

clean: stop ## Para todo y limpia artefactos
	@rm -f $(PID_FILE) $(LOG_FILE)
	@find . -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
	@rm -rf $(FRONTEND_DIR)/.next $(BACKEND_DIR)/.pytest_cache
	@echo "  limpio"
