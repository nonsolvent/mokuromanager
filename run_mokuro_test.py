from mokuro_runner import mokuro_runner
from pathlib import Path
current_dir = Path.cwd()
mymanga = current_dir / 'manga' / '1'
mokuro_runner(mymanga)