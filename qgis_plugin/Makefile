# Makefile for Terrain to STL QGIS Plugin

PLUGIN_NAME = terrain_to_stl
PLUGIN_DIR = $(shell pwd)/$(PLUGIN_NAME)
# Detect QGIS profile path — varies by install method and major version
# QGIS 4.x (conda or system): ~/Library/Application Support/QGIS/QGIS4/profiles/default/python/plugins
# QGIS 3.x (system):          ~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins
QGIS4_PLUGIN_DIR = $(HOME)/Library/Application Support/QGIS/QGIS4/profiles/default/python/plugins
QGIS3_PLUGIN_DIR = $(HOME)/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins

# Prefer QGIS4 dir if it exists, fall back to QGIS3
# Use shell test since make's wildcard doesn't handle spaces in paths
QGIS_PLUGIN_DIR = $(shell if [ -d "$(QGIS4_PLUGIN_DIR)" ]; then echo "$(QGIS4_PLUGIN_DIR)"; else echo "$(QGIS3_PLUGIN_DIR)"; fi)

# Default target: deploy to QGIS plugins directory
default: deploy

# Copy plugin to QGIS plugins directory (cleans pycache on both sides)
deploy:
	find $(PLUGIN_DIR) -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
	find $(PLUGIN_DIR) -name "*.pyc" -delete 2>/dev/null || true
	rm -rf "$(QGIS_PLUGIN_DIR)/$(PLUGIN_NAME)"
	mkdir -p "$(QGIS_PLUGIN_DIR)"
	cp -r $(PLUGIN_DIR) "$(QGIS_PLUGIN_DIR)/"
	@echo "Deployed to $(QGIS_PLUGIN_DIR)/$(PLUGIN_NAME)"
	@echo "Reload with Plugin Reloader or restart QGIS."

# Clean + deploy in one step
reload: clean deploy

# Create a ZIP for distribution
zip:
	cd $(PLUGIN_DIR)/.. && zip -r $(PLUGIN_NAME).zip $(PLUGIN_NAME) -x "*.pyc" -x "*__pycache__*"
	@echo "Created $(PLUGIN_NAME).zip"

# Clean compiled files
clean:
	find $(PLUGIN_DIR) -name "*.pyc" -delete
	find $(PLUGIN_DIR) -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

# Remove from QGIS
uninstall:
	rm -rf "$(QGIS_PLUGIN_DIR)/$(PLUGIN_NAME)"
	@echo "Uninstalled."

.PHONY: default deploy reload zip clean uninstall
