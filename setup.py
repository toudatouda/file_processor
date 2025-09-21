#!/usr/bin/env python3
"""
Setup script for Paddle Document Processing System
"""

from setuptools import setup, find_packages
import os

# Read the README file
with open("README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

# Read requirements
with open("config/requirements.txt", "r", encoding="utf-8") as fh:
    requirements = [line.strip() for line in fh if line.strip() and not line.startswith("#")]

setup(
    name="paddle-document-processor",
    version="1.0.0",
    author="Your Name",
    author_email="your.email@example.com",
    description="Intelligent document processing with Paddle OCR and UIE",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/your-username/paddle-document-processor",
    packages=find_packages(where="src"),
    package_dir={"": "src"},
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "Intended Audience :: End Users/Desktop",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.8",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Topic :: Scientific/Engineering :: Artificial Intelligence",
        "Topic :: Text Processing :: Linguistic",
        "Topic :: Multimedia :: Graphics :: Graphics Conversion",
        "Topic :: Office/Business",
    ],
    python_requires=">=3.8",
    install_requires=requirements,
    extras_require={
        "dev": [
            "pytest>=6.0",
            "black>=22.0",
            "flake8>=4.0",
            "mypy>=0.950",
            "pytest-cov>=3.0",
            "pre-commit>=2.15",
        ],
        "gpu": [
            "paddlepaddle-gpu>=3.0.0",
        ],
    },
    entry_points={
        "console_scripts": [
            "paddle-doc-processor=app.main:main",
            "paddle-doc-server=app.main:run_server",
        ],
    },
    include_package_data=True,
    package_data={
        "app": ["templates/*.html", "static/*"],
        "config": ["*.txt", "*.json"],
        "data": ["samples/*"],
    },
    zip_safe=False,
    keywords="paddle ocr uie document processing extraction pdf",
    project_urls={
        "Bug Reports": "https://github.com/your-username/paddle-document-processor/issues",
        "Source": "https://github.com/your-username/paddle-document-processor",
        "Documentation": "https://github.com/your-username/paddle-document-processor/wiki",
    },
)