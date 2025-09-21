#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UIE Information Extractor - Overhauled Architecture
Based on PDFInfoExtractor patterns with CPU-only optimization
Removes GPU dependencies and implements strategy-based extraction
"""

import os
import json
import logging
import gc
import time
import threading
import re
from typing import List, Dict, Any, Optional, Tuple, Union
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
from abc import ABC, abstractmethod
import warnings

# Core dependencies
try:
    import fitz  # PyMuPDF
    from PIL import Image
    import numpy as np
    import cv2
    PYMUPDF_AVAILABLE = True
except ImportError:
    PYMUPDF_AVAILABLE = False

# Paddle dependencies - optional
try:
    from paddleocr import PaddleOCR
    from paddlenlp import Taskflow
    PADDLE_AVAILABLE = True
except ImportError:
    PADDLE_AVAILABLE = False

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Default configuration following PDFInfoExtractor patterns
DEFAULT_CONFIG = {
    # Model settings - CPU only
    'ocr_confidence_threshold': 0.5,
    'uie_confidence_threshold': 0.7,
    'max_text_length': 5000,
    'batch_size': 1,  # Conservative for CPU
    'max_workers': 1,  # Single-threaded for reliability

    # Processing settings
    'memory_check_interval': 10,
    'auto_cleanup': True,
    'use_cache': True,
    'cache_size': 32,

    # Strategy settings
    'strategy_priority': ['uie', 'regex', 'fallback'],  # Priority order
    'enable_uie': True,
    'enable_regex': True,
    'enable_fallback': True,

    # UI settings
    'show_progress': True,
    'detailed_logging': False,

    # File processing
    'supported_formats': ['.txt', '.pdf', '.jpg', '.jpeg', '.png', '.bmp', '.tiff'],
    'pdf_dpi': 300,
    'ocr_lang': 'ch'
}

class MemoryManager:
    """Memory management following PDFInfoExtractor patterns"""

    def __init__(self, max_memory_percent: float = 80.0):
        self.max_memory_percent = max_memory_percent
        self.memory_usage = []
        self._lock = threading.Lock()
        self._check_counter = 0

    def check_memory_usage(self) -> float:
        """Check current memory usage percentage"""
        try:
            import psutil
            memory = psutil.virtual_memory()
            return memory.percent
        except ImportError:
            # Fallback: use gc collection count as proxy
            return len(gc.get_objects()) / 100000.0 * 100.0

    def should_cleanup(self) -> bool:
        """Determine if memory cleanup is needed"""
        self._check_counter += 1

        # Check every 10 calls or when memory seems high
        if self._check_counter % 10 == 0:
            usage = self.check_memory_usage()
            with self._lock:
                self.memory_usage.append(usage)
                if len(self.memory_usage) > 5:
                    self.memory_usage.pop(0)

            return usage > self.max_memory_percent

        return False

    def cleanup(self, force: bool = False):
        """Perform memory cleanup"""
        if force or self.should_cleanup():
            gc.collect()

            # Clear model caches if needed
            if hasattr(self, 'model_cache'):
                self.model_cache.clear()

            logger.info(f"🧹 Memory cleanup completed (usage: {self.check_memory_usage():.1f}%)")

    def get_memory_stats(self) -> Dict[str, Any]:
        """Get memory usage statistics"""
        current_usage = self.check_memory_usage()
        return {
            'current_usage_percent': current_usage,
            'max_allowed_percent': self.max_memory_percent,
            'cleanup_needed': current_usage > self.max_memory_percent,
            'check_count': self._check_counter
        }

class ResourceManager:
    """Resource management following PDFInfoExtractor patterns"""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.model_cache = {}
        self.extraction_strategies = []
        self._strategy_cache = {}
        self._lock = threading.Lock()

        # Initialize strategies
        self._initialize_strategies()

    def _initialize_strategies(self):
        """Initialize extraction strategies with priority ordering"""
        strategy_configs = {
            'uie': UIEExtractionStrategy,
            'regex': RegexExtractionStrategy,
            'fallback': FallbackExtractionStrategy
        }

        priority_order = self.config.get('strategy_priority', ['uie', 'regex', 'fallback'])

        for strategy_name in priority_order:
            if self.config.get(f'enable_{strategy_name}', True):
                strategy_class = strategy_configs.get(strategy_name)
                if strategy_class:
                    try:
                        strategy = strategy_class(self.config)
                        self.extraction_strategies.append(strategy)
                        logger.info(f"✅ Initialized {strategy_name} extraction strategy")
                    except Exception as e:
                        logger.warning(f"⚠️ Failed to initialize {strategy_name} strategy: {e}")

    def get_available_strategies(self) -> List:
        """Get list of available extraction strategies"""
        return [s for s in self.extraction_strategies if s.is_available()]

    def get_strategy_by_name(self, name: str):
        """Get specific strategy by name"""
        for strategy in self.extraction_strategies:
            if strategy.name == name:
                return strategy
        return None

# Strategy Pattern Implementation
class ExtractionStrategy(ABC):
    """Abstract base class for extraction strategies"""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.name = self.__class__.__name__.replace('ExtractionStrategy', '').lower()
        self._initialized = False

    @abstractmethod
    def is_available(self) -> bool:
        """Check if this strategy is available"""
        pass

    @abstractmethod
    def extract(self, text: str, schema: List[str]) -> Dict[str, List[str]]:
        """Extract information from text"""
        pass

    @abstractmethod
    def get_confidence_score(self) -> float:
        """Get confidence score for this strategy"""
        pass

    def initialize(self):
        """Initialize the strategy"""
        if not self._initialized:
            try:
                self._initialize()
                self._initialized = True
                logger.info(f"✅ {self.name} strategy initialized")
            except Exception as e:
                logger.error(f"❌ Failed to initialize {self.name} strategy: {e}")
                self._initialized = False

    @abstractmethod
    def _initialize(self):
        """Strategy-specific initialization"""
        pass

class UIEExtractionStrategy(ExtractionStrategy):
    """UIE-based extraction strategy - CPU only"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.model = None
        self.confidence_threshold = config.get('uie_confidence_threshold', 0.7)
        self.model_name = config.get('uie_model', 'uie-base')

    def is_available(self) -> bool:
        """Check if UIE is available"""
        return PADDLE_AVAILABLE

    def _initialize(self):
        """Initialize UIE model - CPU only"""
        if not PADDLE_AVAILABLE:
            raise ImportError("PaddleNLP not available")

        logger.info(f"🧠 Initializing UIE model: {self.model_name} (CPU only)")

        # Force CPU usage - no GPU dependencies
        self.model = Taskflow(
            'information_extraction',
            model=self.model_name,
            device='cpu'  # Explicitly force CPU
        )

        logger.info(f"✅ UIE model initialized on CPU")

    def extract(self, text: str, schema: List[str]) -> Dict[str, List[str]]:
        """Extract using UIE with high-confidence filtering"""
        if not self.model or not self._initialized:
            return {}

        try:
            # Set schema for extraction
            self.model.set_schema(schema)
            results = self.model(text)

            if not results or not results[0]:
                return {}

            # Filter results by confidence and clean up
            filtered_results = {}
            for key in schema:
                if key in results[0]:
                    # Filter high-confidence results
                    high_conf_items = []
                    for item in results[0][key]:
                        if isinstance(item, dict):
                            confidence = item.get('probability', 0)
                            extracted_text = item.get('text', '').strip()

                            # Quality filters
                            if (confidence >= self.confidence_threshold and
                                len(extracted_text) > 1 and
                                len(extracted_text) < 100 and  # Reasonable length
                                not extracted_text in ':：，,。；;'):  # Not just punctuation
                                high_conf_items.append(extracted_text)

                    if high_conf_items:
                        filtered_results[key] = list(set(high_conf_items))  # Remove duplicates

            return filtered_results

        except Exception as e:
            logger.warning(f"UIE extraction failed: {e}")
            return {}

    def get_confidence_score(self) -> float:
        """Get confidence score for UIE strategy"""
        return 0.9 if self._initialized else 0.0

class RegexExtractionStrategy(ExtractionStrategy):
    """Regex-based extraction strategy for structured text"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.patterns = self._build_default_patterns()

    def is_available(self) -> bool:
        """Always available"""
        return True

    def _initialize(self):
        """No initialization needed for regex"""
        pass

    def _build_default_patterns(self) -> Dict[str, List[str]]:
        """Build default regex patterns for common entities"""
        return {
            # Company/Organization patterns
            '公司名称': [
                r'公司[名称名][:：]\s*([^\n，,。；;]+)',
                r'企业[名称名][:：]\s*([^\n，,。；;]+)',
                r'单位[名称名][:：]\s*([^\n，,。；;]+)'
            ],
            '项目名称': [
                r'项目[名称名][:：]\s*([^\n，,。；;]+)',
                r'工程[名称名][:：]\s*([^\n，,。；;]+)',
                r'合同[名称名][:：]\s*([^\n，,。；;]+)'
            ],
            # Person patterns
            '负责人': [
                r'负责[人人][:：]\s*([^\n，,。；;]+)',
                r'联系[人人][:：]\s*([^\n，,。；;]+)',
                r'项目[经理][:：]\s*([^\n，,。；;]+)',
                r'法定[代表人][:：]\s*([^\n，,。；;]+)'
            ],
            # Contact patterns
            '电话': [
                r'电话[号码号][:：]\s*([^\n，,。；;]+)',
                r'联系[电话][:：]\s*([^\n，,。；;]+)',
                r'手机[号码号][:：]\s*([^\n，,。；;]+)'
            ],
            '邮箱': [
                r'邮箱[地址][:：]\s*([^\n，,。；;]+)',
                r'电子?邮?件?[:：]\s*([^\n，,。；;]+)',
                r'Email[:：]\s*([^\n，,。；;]+)'
            ],
            # Date patterns
            '日期': [
                r'日[期号][:：]\s*([^\n，,。；;]+)',
                r'时[间期][:：]\s*([^\n，,。；;]+)',
                r'截止[日期][:：]\s*([^\n，,。；;]+)'
            ],
            # Amount patterns
            '金额': [
                r'金[额数][:：]\s*([^\n，,。；;]+)',
                r'价格[:：]\s*([^\n，,。；;]+)',
                r'费用[:：]\s*([^\n，,。；;]+)',
                r'[¥￥]\s*([0-9,，.。]+)'
            ],
            # ID patterns
            '证件号': [
                r'证件[号码][:：]\s*([^\n，,。；;]+)',
                r'身份?[证]?[号码][:：]\s*([^\n，,。；;]+)',
                r'营业?执照?[号码][:：]\s*([^\n，,。；;]+)'
            ]
        }

    def extract(self, text: str, schema: List[str]) -> Dict[str, List[str]]:
        """Extract using regex patterns"""
        results = {}

        for entity_type in schema:
            patterns = self.patterns.get(entity_type, [])

            # Also create dynamic pattern for the exact keyword
            dynamic_pattern = rf'{re.escape(entity_type)}[:：]?\s*([^\n，,。；;]+)'
            patterns = patterns + [dynamic_pattern]

            matches = []
            for pattern in patterns:
                found_matches = re.findall(pattern, text, re.IGNORECASE)
                for match in found_matches:
                    # Clean the extracted text
                    cleaned = match.strip()
                    # Remove trailing punctuation
                    cleaned = re.sub(r'[，,。；;：:]$', '', cleaned)
                    if cleaned and len(cleaned) > 0:
                        matches.append(cleaned)

            if matches:
                # Remove duplicates while preserving order
                seen = set()
                unique_matches = []
                for match in matches:
                    if match not in seen:
                        seen.add(match)
                        unique_matches.append(match)
                results[entity_type] = unique_matches

        return results

    def get_confidence_score(self) -> float:
        """Get confidence score for regex strategy"""
        return 0.8  # High confidence for structured text

class FallbackExtractionStrategy(ExtractionStrategy):
    """Fallback extraction strategy for basic text processing"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)

    def is_available(self) -> bool:
        """Always available"""
        return True

    def _initialize(self):
        """No initialization needed"""
        pass

    def extract(self, text: str, schema: List[str]) -> Dict[str, List[str]]:
        """Basic fallback extraction"""
        results = {}

        for entity_type in schema:
            # Simple keyword-based extraction
            # Look for the keyword and capture surrounding context

            # Pattern 1: Look for sentences containing the keyword
            sentences = re.split(r'[。！？\n]', text)
            relevant_sentences = []

            for sentence in sentences:
                if entity_type in sentence:
                    # Extract the part after the keyword
                    parts = sentence.split(entity_type)
                    if len(parts) > 1:
                        # Take the part after the keyword, clean it up
                        after_keyword = parts[1].strip()
                        # Remove common separators
                        after_keyword = re.sub(r'^[:：\s]+', '', after_keyword)
                        # Take reasonable length
                        if len(after_keyword) > 1 and len(after_keyword) < 100:
                            relevant_sentences.append(after_keyword)

            if relevant_sentences:
                results[entity_type] = list(set(relevant_sentences))

        return results

    def get_confidence_score(self) -> float:
        """Get confidence score for fallback strategy"""
        return 0.5  # Lower confidence for fallback

# Text Extraction Classes
class TextExtractor(ABC):
    """Abstract base class for text extraction"""

    @abstractmethod
    def is_available(self) -> bool:
        """Check if extractor is available"""
        pass

    @abstractmethod
    def extract(self, file_path: str) -> str:
        """Extract text from file"""
        pass

    @abstractmethod
    def get_name(self) -> str:
        """Get extractor name"""
        pass

class PyMuPDFExtractor(TextExtractor):
    """PyMuPDF-based text extractor"""

    def is_available(self) -> bool:
        """Check if PyMuPDF is available"""
        return PYMUPDF_AVAILABLE

    def extract(self, file_path: str) -> str:
        """Extract text using PyMuPDF"""
        if not self.is_available():
            raise ImportError("PyMuPDF not available")

        file_extension = Path(file_path).suffix.lower()

        if file_extension == '.pdf':
            return self._extract_pdf(file_path)
        elif file_extension == '.txt':
            return self._extract_txt(file_path)
        else:
            raise ValueError(f"Unsupported file type: {file_extension}")

    def _extract_pdf(self, file_path: str) -> str:
        """Extract text from PDF"""
        try:
            doc = fitz.open(file_path)
            text = ""
            for page in doc:
                text += page.get_text() + "\n"
            doc.close()
            return text.strip()
        except Exception as e:
            raise Exception(f"PDF extraction failed: {e}")

    def _extract_txt(self, file_path: str) -> str:
        """Extract text from TXT file"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return f.read().strip()
        except Exception as e:
            raise Exception(f"Text file extraction failed: {e}")

    def get_name(self) -> str:
        return "PyMuPDF"

class OCRTextExtractor(TextExtractor):
    """OCR-based text extractor"""

    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or {}
        self.ocr_engine = None

    def is_available(self) -> bool:
        """Check if OCR is available"""
        return PADDLE_AVAILABLE

    def extract(self, file_path: str) -> str:
        """Extract text using OCR"""
        if not self.is_available():
            raise ImportError("PaddleOCR not available")

        if not self.ocr_engine:
            self._initialize_ocr()

        try:
            file_extension = Path(file_path).suffix.lower()

            if file_extension in ['.pdf']:
                return self._extract_pdf_with_ocr(file_path)
            elif file_extension in ['.jpg', '.jpeg', '.png', '.bmp', '.tiff']:
                return self._extract_image_with_ocr(file_path)
            else:
                raise ValueError(f"OCR not supported for: {file_extension}")

        except Exception as e:
            raise Exception(f"OCR extraction failed: {e}")

    def _initialize_ocr(self):
        """Initialize OCR engine - CPU only"""
        logger.info("🔍 Initializing PaddleOCR (CPU only)")

        self.ocr_engine = PaddleOCR(
            lang=self.config.get('ocr_lang', 'ch'),
            use_gpu=False,  # Force CPU
            text_rec_score_thresh=self.config.get('ocr_confidence_threshold', 0.5)
        )

    def _extract_pdf_with_ocr(self, file_path: str) -> str:
        """Extract text from PDF using OCR"""
        # Convert PDF to images first
        try:
            import pdf2image
            images = pdf2image.convert_from_path(file_path, dpi=self.config.get('pdf_dpi', 300))

            all_text = []
            for i, image in enumerate(images):
                image_array = np.array(image)
                result = self.ocr_engine.ocr(image_array, cls=False)

                if result and result[0]:
                    page_text = []
                    for line in result[0]:
                        if line and len(line) >= 2:
                            text = line[1][0]
                            confidence = line[1][1]
                            if confidence > self.config.get('ocr_confidence_threshold', 0.5):
                                page_text.append(text)

                    if page_text:
                        all_text.append(f"=== Page {i+1} ===\n" + "\n".join(page_text))

            return "\n\n".join(all_text)

        except ImportError:
            raise ImportError("pdf2image not available for PDF OCR")

    def _extract_image_with_ocr(self, file_path: str) -> str:
        """Extract text from image using OCR"""
        try:
            from PIL import Image
            image = Image.open(file_path)
            image_array = np.array(image)

            result = self.ocr_engine.ocr(image_array, cls=False)

            if result and result[0]:
                text_lines = []
                for line in result[0]:
                    if line and len(line) >= 2:
                        text = line[1][0]
                        confidence = line[1][1]
                        if confidence > self.config.get('ocr_confidence_threshold', 0.5):
                            text_lines.append(text)

                return "\n".join(text_lines)

            return ""

        except Exception as e:
            raise Exception(f"Image OCR failed: {e}")

    def get_name(self) -> str:
        return "PaddleOCR"

class FallbackTextExtractor(TextExtractor):
    """Fallback text extractor for basic files"""

    def is_available(self) -> bool:
        """Always available"""
        return True

    def extract(self, file_path: str) -> str:
        """Basic text extraction fallback"""
        try:
            file_extension = Path(file_path).suffix.lower()

            if file_extension == '.txt':
                with open(file_path, 'r', encoding='utf-8') as f:
                    return f.read().strip()
            else:
                # For other formats, try to read as text
                with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                    return f.read().strip()

        except Exception as e:
            raise Exception(f"Fallback extraction failed: {e}")

    def get_name(self) -> str:
        return "Fallback"

# Main UIE Processor Class
class UIEProcessor:
    """Main UIE processor following PDFInfoExtractor patterns"""

    def __init__(self, config: Optional[Dict[str, Any]] = None, use_gpu: bool = False):
        """
        Initialize UIE processor

        Args:
            config: Configuration dictionary
            use_gpu: GPU flag (ignored - forced CPU only)
        """
        # Force CPU only - remove GPU dependency
        self.use_gpu = False
        self.config = self._merge_config(config)

        # Initialize managers following PDFInfoExtractor patterns
        self.memory_manager = MemoryManager(
            max_memory_percent=self.config.get('memory_threshold', 80.0)
        )
        self.resource_manager = ResourceManager(self.config)

        # Progress tracking
        self.show_progress = self.config.get('show_progress', True)
        self.detailed_logging = self.config.get('detailed_logging', False)

        # Initialize text extractors
        self.text_extractors = self._initialize_text_extractors()

        logger.info("🚀 UIE Processor initialized (CPU-only mode)")

    def _merge_config(self, user_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Merge user config with defaults"""
        config = DEFAULT_CONFIG.copy()
        if user_config:
            config.update(user_config)
        return config

    def _initialize_text_extractors(self) -> List[TextExtractor]:
        """Initialize text extractors in priority order"""
        extractors = []

        # Priority 1: PyMuPDF for direct text extraction
        if PYMUPDF_AVAILABLE:
            extractors.append(PyMuPDFExtractor())

        # Priority 2: OCR for images and scanned PDFs
        if PADDLE_AVAILABLE:
            extractors.append(OCRTextExtractor(self.config))

        # Priority 3: Fallback extractor
        extractors.append(FallbackTextExtractor())

        return extractors

    def process_document(self, file_path: str, keywords: str) -> Dict[str, Any]:
        """
        Process document and extract information

        Args:
            file_path: Path to document file
            keywords: Comma-separated keywords for extraction

        Returns:
            Extraction results
        """
        logger.info(f"🎯 Processing document: {file_path}")
        start_time = time.time()

        try:
            # 1. Input validation
            if not os.path.exists(file_path):
                return {'error': f'File not found: {file_path}'}

            # 2. Parse keywords
            keywords_list = self._parse_keywords(keywords)
            if not keywords_list:
                return {'error': 'No valid keywords provided'}

            # 3. Text extraction with fallback strategies
            logger.info("🔍 Extracting text from document...")
            text = self._extract_text_with_fallback(file_path)

            if not text.strip():
                return {'error': 'No text could be extracted from document'}

            logger.info(f"✅ Text extraction complete: {len(text)} characters")

            # 4. Information extraction using strategies
            logger.info("🔬 Extracting information using strategies...")
            extraction_results = self._extract_information(text, keywords_list)

            # 5. Compile final results
            result = self._compile_results(file_path, text, extraction_results, start_time)

            logger.info(f"✅ Document processing complete in {result['processing_time']:.2f}s")
            return result

        except Exception as e:
            logger.error(f"Document processing failed: {e}")
            return {'error': f'Processing failed: {str(e)}'}

    def _parse_keywords(self, keywords: str) -> List[str]:
        """Parse comma-separated keywords"""
        if not keywords:
            return []

        # Split by comma and clean
        keyword_list = [k.strip() for k in keywords.split(',') if k.strip()]
        return keyword_list

    def _extract_text_with_fallback(self, file_path: str) -> str:
        """Extract text using multiple fallback strategies"""
        file_extension = Path(file_path).suffix.lower()

        # Check if file type is supported
        supported_formats = self.config.get('supported_formats', ['.txt', '.pdf', '.jpg', '.jpeg', '.png', '.bmp', '.tiff'])
        if file_extension not in supported_formats:
            raise ValueError(f"Unsupported file format: {file_extension}")

        # Try each extractor in priority order
        for extractor in self.text_extractors:
            if extractor.is_available():
                try:
                    logger.info(f"📝 Trying {extractor.get_name()} extractor...")
                    text = extractor.extract(file_path)

                    if text and text.strip():
                        logger.info(f"✅ {extractor.get_name()} extraction successful")
                        return text
                    else:
                        logger.warning(f"⚠️ {extractor.get_name()} returned empty text")

                except Exception as e:
                    logger.warning(f"❌ {extractor.get_name()} extraction failed: {e}")
                    continue
            else:
                logger.debug(f"⏭️ {extractor.get_name()} not available")

        # If all extractors failed
        raise Exception("All text extraction methods failed")

    def _extract_information(self, text: str, schema: List[str]) -> Dict[str, List[str]]:
        """Extract information using available strategies"""

        # Check memory periodically
        self.memory_manager.cleanup()

        # Get available strategies
        available_strategies = self.resource_manager.get_available_strategies()

        if not available_strategies:
            logger.warning("⚠️ No extraction strategies available")
            return {}

        # Try strategies in priority order
        all_results = {}
        successful_strategies = []

        for strategy in available_strategies:
            try:
                logger.info(f"🧠 Trying {strategy.name} extraction strategy...")

                # Extract using this strategy
                strategy_results = strategy.extract(text, schema)

                if strategy_results:
                    successful_strategies.append(strategy.name)

                    # Merge results - prefer earlier strategies
                    for key, values in strategy_results.items():
                        if key not in all_results and values:  # Only add if not already found
                            all_results[key] = values
                            logger.debug(f"  📌 Found {key}: {values}")

                # If we found all requested entities, stop
                if len(all_results) == len(schema):
                    logger.info(f"✅ All entities found using {strategy.name}")
                    break

            except Exception as e:
                logger.warning(f"⚠️ {strategy.name} strategy failed: {e}")
                continue

        logger.info(f"✅ Extraction complete using strategies: {successful_strategies}")
        logger.info(f"  Found {len(all_results)}/{len(schema)} entity types")

        return all_results

    def _compile_results(self, file_path: str, text: str, extraction_results: Dict[str, List[str]], start_time: float) -> Dict[str, Any]:
        """Compile final results"""

        # Calculate statistics
        total_entities = len(extraction_results)
        total_extractions = sum(len(values) for values in extraction_results.values())

        # Get memory stats
        memory_stats = self.memory_manager.get_memory_stats()

        result = {
            'file_path': file_path,
            'full_text': text[:1000] + "..." if len(text) > 1000 else text,
            'extracted_info': extraction_results,
            'processing_time': time.time() - start_time,
            'statistics': {
                'text_length': len(text),
                'entities_found': total_entities,
                'total_extractions': total_extractions,
                'success_rate': total_entities / len(self._parse_keywords("dummy")) if extraction_results else 0
            },
            'memory_stats': memory_stats,
            'strategies_used': [],  # Will be populated by extraction process
            'extraction_method': 'strategy_based'
        }

        return result

    def get_system_status(self) -> Dict[str, Any]:
        """Get system status information"""
        return {
            'paddle_available': PADDLE_AVAILABLE,
            'pymupdf_available': PYMUPDF_AVAILABLE,
            'memory_stats': self.memory_manager.get_memory_stats(),
            'available_strategies': [s.name for s in self.resource_manager.get_available_strategies()],
            'config': self.config
        }

    def cleanup(self):
        """Cleanup resources"""
        logger.info("🧹 Cleaning up UIE processor resources...")

        # Clean memory
        self.memory_manager.cleanup(force=True)

        # Clear model caches
        if hasattr(self.resource_manager, 'model_cache'):
            self.resource_manager.model_cache.clear()

        logger.info("✅ Cleanup complete")

    def __enter__(self):
        """Context manager entry"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit with cleanup"""
        self.cleanup()

# Convenience function for backward compatibility
def process_document(file_path: str, keywords: str, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Convenience function for document processing"""
    with UIEProcessor(config=config) as processor:
        return processor.process_document(file_path, keywords)

if __name__ == '__main__':
    # Test the new UIE processor
    test_content = """
    项目名称: 智能文档处理系统升级
    项目编号: PRJ-2024-001
    项目负责人: 张三
    项目金额: 500000元
    开始日期: 2024-01-15
    结束日期: 2024-12-31
    联系电话: 13800138000
    邮箱地址: zhangsan@example.com
    """

    test_file_path = "test_new_uie.txt"
    with open(test_file_path, 'w', encoding='utf-8') as f:
        f.write(test_content)

    test_keywords = "项目名称,项目编号,项目负责人,项目金额,联系电话,邮箱地址"

    try:
        print("=== 🧪 Testing New UIE Processor ===")
        result = process_document(test_file_path, test_keywords)

        print(f"\n📄 Processing Results:")
        print(f"  File: {result['file_path']}")
        print(f"  Processing time: {result['processing_time']:.2f}s")
        print(f"  Text length: {result['statistics']['text_length']} chars")
        print(f"  Entities found: {result['statistics']['entities_found']}")

        print(f"\n🔍 Extracted Information:")
        for key, values in result['extracted_info'].items():
            print(f"  📌 {key}: {values}")

        # Cleanup
        if os.path.exists(test_file_path):
            os.remove(test_file_path)

    except Exception as e:
        print(f"❌ Test failed: {e}")
        import traceback
        traceback.print_exc()