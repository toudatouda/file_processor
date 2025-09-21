#!/usr/bin/env python3
"""
Comprehensive unit test for UIE.py to diagnose dependency and environment issues.
Tests each component individually to identify specific problems.
"""

import sys
import os
import traceback
import json
from datetime import datetime

# Add the app directory to Python path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'app'))

def test_environment():
    """Test basic environment and Python version"""
    print("=== ENVIRONMENT TEST ===")
    print(f"Python Version: {sys.version}")
    print(f"Python Executable: {sys.executable}")
    print(f"Working Directory: {os.getcwd()}")
    print(f"System Platform: {sys.platform}")
    print()

def test_basic_imports():
    """Test basic library imports"""
    print("=== BASIC IMPORTS TEST ===")
    try:
        import fitz
        print("✅ PyMuPDF (fitz) imported successfully")
    except ImportError as e:
        print(f"❌ PyMuPDF import failed: {e}")

    try:
        from PIL import Image
        print("✅ PIL (Pillow) imported successfully")
    except ImportError as e:
        print(f"❌ PIL import failed: {e}")

    try:
        import numpy as np
        print("✅ NumPy imported successfully")
    except ImportError as e:
        print(f"❌ NumPy import failed: {e}")

    try:
        import cv2
        print("✅ OpenCV imported successfully")
    except ImportError as e:
        print(f"❌ OpenCV import failed: {e}")
    print()

def test_paddle_imports():
    """Test Paddle-related imports"""
    print("=== PADDLE IMPORTS TEST ===")
    try:
        import paddle
        print(f"✅ Paddle imported successfully - Version: {paddle.__version__}")
    except ImportError as e:
        print(f"❌ Paddle import failed: {e}")

    try:
        from paddleocr import PaddleOCR
        print("✅ PaddleOCR imported successfully")
    except ImportError as e:
        print(f"❌ PaddleOCR import failed: {e}")

    try:
        from paddlenlp import Taskflow
        print("✅ PaddleNLP Taskflow imported successfully")
    except ImportError as e:
        print(f"❌ PaddleNLP Taskflow import failed: {e}")
    print()

def test_paddleocr_initialization():
    """Test PaddleOCR initialization"""
    print("=== PADDLEOCR INITIALIZATION TEST ===")
    try:
        from paddleocr import PaddleOCR
        print("Initializing PaddleOCR with CPU-only mode...")
        ocr_engine = PaddleOCR(use_angle_cls=True, lang="ch", use_gpu=False)
        print("✅ PaddleOCR initialized successfully")
        return ocr_engine
    except Exception as e:
        print(f"❌ PaddleOCR initialization failed: {e}")
        print(f"Error type: {type(e)}")
        traceback.print_exc()
        return None

def test_pdf_processing(pdf_path):
    """Test PDF processing with PyMuPDF"""
    print("=== PDF PROCESSING TEST ===")
    try:
        import fitz
        print(f"Opening PDF: {pdf_path}")
        doc = fitz.open(pdf_path)
        print(f"✅ PDF opened successfully - {doc.page_count} pages")

        # Test first page
        if doc.page_count > 0:
            page = doc.load_page(0)
            text = page.get_text()
            print(f"✅ First page text extraction: {len(text)} characters")
            if text.strip():
                print(f"First 100 chars: {text[:100]}")
            else:
                print("⚠️ No text found - likely scanned image")

            # Test image conversion
            pix = page.get_pixmap(matrix=fitz.Matrix(300/72, 300/72))
            print(f"✅ Page converted to image: {pix.width}x{pix.height}")

        doc.close()
        return True
    except Exception as e:
        print(f"❌ PDF processing failed: {e}")
        traceback.print_exc()
        return False

def test_image_processing():
    """Test image processing capabilities"""
    print("=== IMAGE PROCESSING TEST ===")
    try:
        from PIL import Image
        import numpy as np
        import cv2

        # Create a test image
        test_image = Image.new('RGB', (100, 100), color='white')
        print("✅ Test image created successfully")

        # Convert to numpy array
        np_image = np.array(test_image)
        print(f"✅ Image converted to numpy array: {np_image.shape}")

        # Test OpenCV operations
        gray = cv2.cvtColor(np_image, cv2.COLOR_RGB2GRAY)
        print(f"✅ Grayscale conversion successful: {gray.shape}")

        _, binary = cv2.threshold(gray, 128, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        print("✅ Binary thresholding successful")

        return True
    except Exception as e:
        print(f"❌ Image processing failed: {e}")
        traceback.print_exc()
        return False

def test_uie_extraction():
    """Test UIE information extraction"""
    print("=== UIE EXTRACTION TEST ===")
    try:
        from paddlenlp import Taskflow
        print("Initializing UIE Taskflow...")
        uie_engine = Taskflow('information_extraction', schema=['test'])
        print("✅ UIE Taskflow initialized successfully")
        return uie_engine
    except Exception as e:
        print(f"❌ UIE initialization failed: {e}")
        print(f"Error type: {type(e)}")
        traceback.print_exc()
        return None

def test_full_uie_module(pdf_path, keywords):
    """Test the full UIE module"""
    print("=== FULL UIE MODULE TEST ===")
    try:
        from core.uie import process_document
        print(f"Testing UIE with file: {pdf_path}")
        print(f"Keywords: {keywords}")

        result = process_document(pdf_path, keywords)
        print("✅ UIE module executed successfully")
        print(f"Result keys: {list(result.keys())}")

        if 'error' in result:
            print(f"❌ Processing error: {result['error']}")
        else:
            print(f"✅ Processing successful")
            print(f"File type: {result.get('file_type', 'Unknown')}")
            print(f"Processing method: {result.get('processing_method', 'Unknown')}")
            print(f"Text length: {len(result.get('extracted_text', ''))}")
            print(f"UIE extraction keys: {list(result.get('uie_extraction', {}).keys())}")

        return result
    except Exception as e:
        print(f"❌ Full UIE module test failed: {e}")
        print(f"Error type: {type(e)}")
        traceback.print_exc()
        return {'error': str(e)}

def test_ocr_with_image(ocr_engine=None):
    """Test OCR with a simple image"""
    print("=== OCR IMAGE TEST ===")
    try:
        if ocr_engine is None:
            print("⚠️ No OCR engine available, skipping image test")
            return None

        from PIL import Image
        import numpy as np

        # Create a simple test image with text
        test_image = Image.new('RGB', (200, 50), color='white')
        print("✅ Test image created for OCR")

        # Convert to numpy array
        np_image = np.array(test_image)
        print(f"✅ Image shape: {np_image.shape}")

        print("Testing OCR on image...")
        ocr_result = ocr_engine.ocr(np_image)
        print(f"✅ OCR completed: {type(ocr_result)}")
        print(f"OCR result: {ocr_result}")

        return ocr_result
    except Exception as e:
        print(f"❌ OCR image test failed: {e}")
        traceback.print_exc()
        return None

def main():
    """Run all diagnostic tests"""
    print("🧪 UIE MODULE DIAGNOSTIC TEST")
    print("=" * 50)
    print(f"Test started at: {datetime.now()}")
    print()

    # Basic tests
    test_environment()
    test_basic_imports()
    test_paddle_imports()

    # Component tests
    ocr_engine = test_paddleocr_initialization()

    # File tests
    pdf_path = "testfile.pdf"
    if os.path.exists(pdf_path):
        test_pdf_processing(pdf_path)
    else:
        print(f"⚠️ Test PDF not found: {pdf_path}")

    test_image_processing()
    uie_engine = test_uie_extraction()

    # OCR test
    test_ocr_with_image(ocr_engine)

    # Full module test
    if os.path.exists(pdf_path):
        result = test_full_uie_module(pdf_path, "项目名称")

        # Save detailed results
        with open('uie_test_results.json', 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"\n📊 Detailed results saved to: uie_test_results.json")

    print(f"\n✅ Test completed at: {datetime.now()}")
    print("=" * 50)

if __name__ == "__main__":
    main()