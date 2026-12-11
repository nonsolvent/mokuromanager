import os
import sys
from pathlib import Path
import subprocess

# Get folder containing this launcher
base_dir = Path(__file__).parent

# Set working directory to script folder
os.chdir(base_dir)

# Call main.py with the current Python interpreter
try:
    # Use sys.executable to ensure the correct Python is used
    subprocess.run([sys.executable, "window.py"], check=True)
except subprocess.CalledProcessError as e:
    print("window.py exited with error:", e)
    input("Press Enter to exit...")