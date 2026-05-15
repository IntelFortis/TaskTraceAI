#!/bin/bash
set -e

echo "========================================"
echo "  TaskTraceAI - Installer"
echo "========================================"
echo ""

# Check Python
if ! command -v python3 &> /dev/null; then
    echo "[ERROR] Python 3.11+ is required."
    exit 1
fi

echo "[1/3] Installing TaskTraceAI package..."
pip install -e .

echo "[2/3] Installing optional dependencies..."
pip install -e ".[local]"

echo "[3/3] Creating config..."
mkdir -p "$HOME/.tasktraceai"

echo ""
echo "========================================"
echo "  Installation complete!"
echo ""
echo "  Run: tasktraceai run 'your task here'"
echo "  Dashboard: tasktraceai serve"
echo "========================================"
