"""PyInstaller entry point for the bundled CLIPFORGE backend."""
import multiprocessing

from clipforge.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
