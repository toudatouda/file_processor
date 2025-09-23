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
    'strategy_priority': ['regex', 'uie', 'fallback'],  # Priority order
    'enable_uie': True,
    'enable_regex': True,
    'enable_fallback': True,

    # UI settings
    'show_progress': True,
    'detailed_logging': False,

    # File processing
    'supported_formats': ['.txt', '.pdf', '.jpg', '.jpeg', '.png', '.bmp', '.tiff'],
    'pdf_dpi': 300,
    'ocr_lang': 'ch',
    'uie_model_path': None  # Path to a fine-tuned UIE model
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

                        # Ensure strategies are initialized (so UIE loads its model)
                        try:
                            strategy.initialize()
                        except Exception as init_err:
                            logger.warning(f"⚠️ Failed to initialize strategy '{strategy_name}': {init_err}")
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
    def extract(self, text: str, schema: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        """
        Extract information from text.

        Returns:
            A dictionary where keys are entity types and values are lists of extraction dictionaries.
            Each extraction dictionary should have: {'text': str, 'confidence': float, 'source': str}
        """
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
    """UIE-based extraction strategy - CPU only with advanced processing."""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.model = None
        self.confidence_threshold = config.get('uie_confidence_threshold', 0.7)
        self.model_name = config.get('uie_model', 'uie-base')
        self.model_path = config.get('uie_model_path')
        self.chunk_size = config.get('uie_chunk_size', 512)
        self.chunk_overlap = config.get('uie_chunk_overlap', 64)

    def is_available(self) -> bool:
        """Check if UIE is available"""
        return PADDLE_AVAILABLE

    def _initialize(self):
        """Initialize UIE model - CPU only. Prioritizes local fine-tuned model."""
        if not PADDLE_AVAILABLE:
            raise ImportError("PaddleNLP not available")

        # Determine whether to load a local model or a pre-trained one
        model_to_load = self.model_path if self.model_path and os.path.exists(self.model_path) else self.model_name
        
        logger.info(f"🧠 Initializing UIE model from: {model_to_load} (CPU only)")

        # Force CPU usage - no GPU dependencies
        self.model = Taskflow(
            'information_extraction',
            model=model_to_load,
            device='cpu',  # Explicitly force CPU
            max_seq_len=self.chunk_size
        )

        logger.info(f"✅ UIE model initialized on CPU")

    def _chunk_text(self, text: str) -> List[str]:
        """Splits text into overlapping chunks."""
        if len(text) <= self.chunk_size:
            return [text]
        
        chunks = []
        start = 0
        while start < len(text):
            end = start + self.chunk_size
            chunks.append(text[start:end])
            if end >= len(text):
                break
            start += (self.chunk_size - self.chunk_overlap)
        return chunks

    def _is_valid_extraction(self, entity_type: str, text: str) -> bool:
        """Rule-based validation for extracted text."""
        if not text:
            return False
        
        financial_entities = ['项目投资', '投资预算', '合同金额', '注册资本', '金额', '项目金额', '建设金额']
        if entity_type in financial_entities:
            if not any(char.isdigit() for char in text):
                logger.warning(f"UIE_VALIDATION: Rejecting '{text}' for financial entity '{entity_type}' (no digits).")
                return False
        
        # Add more rules here as needed, e.g., for dates
        # if '日期' in entity_type:
        #     if not re.search(r'\d{4}[-年]', text):
        #         return False

        return True

    def extract(self, text: str, schema: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        """
        Extract using UIE with chunking, batch schema, and post-processing validation.
        """
        if not self.model or not self._initialized:
            return {}

        # --- 1. Set Batch Schema ---
        self.model.set_schema(schema)
        
        # --- 2. Process Text in Chunks ---
        text_chunks = self._chunk_text(text)
        all_results = {}

        for chunk in text_chunks:
            try:
                # Run inference on the chunk
                chunk_results = self.model(chunk)
                
                # The result is a list containing one dictionary
                if not chunk_results or not chunk_results[0]:
                    continue
                
                processed_results = chunk_results[0]

                # --- 3. Filter, Validate, and Aggregate Results ---
                for key, items in processed_results.items():
                    if key not in schema:
                        continue

                    if key not in all_results:
                        all_results[key] = []

                    for item in items:
                        if isinstance(item, dict):
                            confidence = item.get('probability', 0)
                            extracted_text = item.get('text', '').strip()

                            # Quality and validation filters
                            if (confidence >= self.confidence_threshold and
                                self._is_valid_extraction(key, extracted_text) and
                                len(extracted_text) > 1 and
                                len(extracted_text) < 100 and
                                extracted_text not in ':：，,。；;'):
                                all_results[key].append({
                                    'text': extracted_text,
                                    'confidence': confidence,
                                    'source': self.name
                                })
            except Exception as e:
                logger.warning(f"UIE extraction on chunk failed: {e}")
                continue

        # --- 4. Deduplicate and Sort Final Results ---
        final_results = {}
        for key, items in all_results.items():
            if not items:
                continue
            
            # Remove duplicates, keeping the one with the highest confidence
            seen = {}
            for item in items:
                if item['text'] not in seen or item['confidence'] > seen[item['text']]['confidence']:
                    seen[item['text']] = item
            
            unique_items = list(seen.values())
            
            # Sort by confidence, highest first
            final_results[key] = sorted(unique_items, key=lambda x: x['confidence'], reverse=True)

        return final_results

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

    def _build_default_patterns(self) -> Dict[str, List[Tuple[str, float]]]:
        """
        Build default regex patterns with confidence scores.
        Returns:
            A dictionary where keys are entity types and values are lists of (pattern, confidence_score) tuples.
        """
        return {
            # High confidence for specific, structured patterns
            '统一社会信用代码': [(r'统一社会信用代码[:：]\s*([A-Z0-9]{18})', 0.95)],
            '发文字号': [(r'\w+\s*〔\d{4}〕\s*\d+\s*号', 0.95)],
            '日期': [(r'成文日期[:：]\s*(\d{4}年\d{1,2}月\d{1,2}日)', 0.9)],

            # Medium-high confidence for financial data with clear markers
            '项目投资': [
                (r'项目总投资为\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'投资估算[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'项目投资[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.8)
            ],
            '投资预算': [
                (r'投资预算[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'投资总额[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'总投资[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.8)
            ],
            '合同金额': [
                (r'合同金额[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'中标金额[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'成交金额[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.85)
            ],
            '注册资本': [(r'注册资本[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.85)],

            # Medium confidence for semi-structured data
            '公司名称': [
                (r'公司[名称名][:：]\s*([^\n，,。；;]+)', 0.75),
                (r'企业[名称名][:：]\s*([^\n，,。；;]+)', 0.75),
                (r'单位[名称名][:：]\s*([^\n，,。；;]+)', 0.7)
            ],
            '项目金额': [
                (r'项目总投资为\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'投资估算[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'项目投资[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.8)
            ],
            '项目名称': [
                (r'项目名称[:：]\s*([^\n，,。；;]+)', 0.8),
                (r'项目[名称名][:：]\s*([^\n，,。；;]+)', 0.75),
                (r'工程[名称名][:：]\s*([^\n，,。；;]+)', 0.75)
            ],
            '项目背景': [(r'项目背景\n([\s\S]+?)(?=\n\s*[一二三四五六七八九十]、)', 0.8)],
            '建设背景': [(r'项目背景\n([\s\S]+?)(?=\n\s*[一二三四五六七八九十]、)', 0.8)],
            '建设金额': [
                (r'项目总投资为\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'投资估算[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.85),
                (r'项目投资[:：]\s*([\d,.]+\s*(?:万?元|亿))', 0.8)
            ],
            '建设单位': [
                (r'广西来宾广投银海铝业有限责任公司', 0.9), # Exact match is high confidence
                (r'广西铝业集团有限公司', 0.9)
            ],
            '招标单位': [
                (r'招标人[:：]\s*([^\n]+)', 0.75),
                (r'招标单位[:：]\s*([^\n]+)', 0.75)
            ],
            '中标单位': [
                (r'中标人[:：]\s*([^\n]+)', 0.75),
                (r'中标单位[:：]\s*([^\n]+)', 0.75)
            ],
        }

    def _is_valid_match(self, entity_type: str, match_text: str) -> bool:
        """Validate if a regex match is plausible for the given entity type."""
        
        financial_entities = ['项目投资', '投资预算', '合同金额', '注册资本', '金额', '项目金额']
        if entity_type in financial_entities:
            if match_text in ['公司', '集团', '单位', '企业']:
                logger.warning(f"REGEX_VALIDATION: Rejecting '{match_text}' for financial entity '{entity_type}'.")
                return False
            if not any(char.isdigit() for char in match_text):
                logger.warning(f"REGEX_VALIDATION: Rejecting '{match_text}' for financial entity '{entity_type}' (no digits).")
                return False
            return True

        descriptive_entities = ['项目背景', '采购内容', '项目名称', '建设背景']
        if entity_type in descriptive_entities:
            if match_text.isdigit():
                logger.warning(f"REGEX_VALIDATION: Rejecting '{match_text}' for descriptive entity '{entity_type}' (is digit).")
                return False
            if match_text in ['公司', '集团', '单位', '企业']:
                logger.warning(f"REGEX_VALIDATION: Rejecting '{match_text}' for descriptive entity '{entity_type}'.")
                return False
            if len(match_text) < 3:
                logger.warning(f"REGEX_VALIDATION: Rejecting '{match_text}' for descriptive entity '{entity_type}' (too short).")
                return False
            return True
        return True

    def extract(self, text: str, schema: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        """Extract using regex patterns and return detailed results with confidence scores."""
        logger.info(f"🔍 REGEX: Starting regex extraction for {len(schema)} keywords: {schema}")
        results = {}

        for entity_type in schema:
            all_matches = []
            
            # Predefined, scored patterns
            patterns = self.patterns.get(entity_type, [])
            for pattern, confidence in patterns:
                found_matches = re.findall(pattern, text, re.IGNORECASE)
                for match in found_matches:
                    cleaned = match.strip()
                    cleaned = re.sub(r'[，,。；;：:]$', '', cleaned)
                    if cleaned:
                        all_matches.append({'text': cleaned, 'confidence': confidence, 'source': self.name})

            # Dynamic, lower-confidence pattern
            dynamic_pattern = rf'{re.escape(entity_type)}[:：]?\s*([^\n，,。；;]+)'
            found_matches = re.findall(dynamic_pattern, text, re.IGNORECASE)
            for match in found_matches:
                cleaned = match.strip()
                cleaned = re.sub(r'[，,。；;：:]$', '', cleaned)
                if cleaned:
                    all_matches.append({'text': cleaned, 'confidence': 0.6, 'source': f'{self.name}_dynamic'})

            if not all_matches:
                continue

            # Validate and filter matches
            validated_matches = []
            for match in all_matches:
                if self._is_valid_match(entity_type, match['text']):
                    validated_matches.append(match)
                else:
                    logger.info(f"🔍 REGEX: Match '{match['text']}' for '{entity_type}' rejected by validation.")

            if validated_matches:
                # Remove duplicates, keeping the one with the highest confidence
                seen = {}
                for match in validated_matches:
                    if match['text'] not in seen or match['confidence'] > seen[match['text']]['confidence']:
                        seen[match['text']] = match
                
                unique_matches = list(seen.values())
                # Sort by confidence
                results[entity_type] = sorted(unique_matches, key=lambda x: x['confidence'], reverse=True)
                logger.info(f"🔍 REGEX: Found {len(unique_matches)} valid results for '{entity_type}'")

        logger.info(f"🔍 REGEX: Final regex results keys: {list(results.keys())}")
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

    def extract(self, text: str, schema: List[str]) -> Dict[str, List[Dict[str, Any]]]:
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
                            relevant_sentences.append({
                                'text': after_keyword,
                                'confidence': 0.5,
                                'source': self.name
                            })

            if relevant_sentences:
                results[entity_type] = relevant_sentences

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
        """Extract text from PDF with quality check"""
        try:
            doc = fitz.open(file_path)
            text = ""
            for page in doc:
                page_text = page.get_text()
                if page_text.strip():
                    text += page_text + "\n"
            doc.close()

            # If no meaningful text found, this is likely a scanned PDF
            if not text.strip() or len(text.strip()) < 10:
                logger.info("🔍 PyMuPDF: No meaningful text found - likely scanned PDF, will try OCR")
                # Return empty to trigger OCR fallback
                return ""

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

            if file_extension == '.pdf':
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
        """Extract text from PDF using OCR with preprocessing and detailed logging"""
        # Convert PDF to images first
        try:
            import pdf2image
            images = pdf2image.convert_from_path(file_path, dpi=self.config.get('pdf_dpi', 300))
            logger.info(f"📄 OCR: Converted PDF to {len(images)} pages.")

            all_text = []
            for i, image in enumerate(images):
                logger.info(f"OCR: Processing page {i + 1}/{len(images)}...")
                image_array = np.array(image)

                # --- Image Preprocessing to improve OCR accuracy ---
                # 1. Convert to grayscale
                gray_image = cv2.cvtColor(image_array, cv2.COLOR_BGR2GRAY)
                
                # 2. Apply thresholding to get a clean binary image
                _, binary_image = cv2.threshold(gray_image, 150, 255, cv2.THRESH_BINARY)
                
                # Pass the preprocessed image to the OCR engine
                result = self.ocr_engine.ocr(binary_image, cls=False)

                if result and result[0]:
                    page_text = []
                    for line in result[0]:
                        if line and len(line) >= 2:
                            text = line[1][0]
                            confidence = line[1][1]
                            if confidence > self.config.get('ocr_confidence_threshold', 0.5):
                                page_text.append(text)
                    
                    logger.info(f"OCR: Extracted {len(page_text)} lines from page {i + 1}.")
                    if page_text:
                        all_text.append(f"=== Page {i+1} ===\n" + "\n".join(page_text))

            return "\n\n".join(all_text)

        except ImportError:
            raise ImportError("pdf2image not available for PDF OCR")
        except Exception as e:
            logger.error(f"An error occurred during PDF OCR processing: {e}", exc_info=True)
            raise Exception(f"PDF OCR failed: {e}")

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
        logger.info(f"🎯 UIE: Starting document processing")
        logger.info(f"🎯 UIE: File: {file_path}")
        logger.info(f"🎯 UIE: Keywords string: '{keywords}'")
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

            # Ensure all requested keywords are present in the final results (empty list if not found)
            ordered_results = {key: extraction_results.get(key, []) for key in keywords_list}

            # 5. Compile final results
            result = self._compile_results(file_path, text, ordered_results, start_time, keywords_list)

            logger.info(f"✅ Document processing complete in {result['processing_time']:.2f}s")
            return result

        except Exception as e:
            logger.error(f"Document processing failed: {e}")
            return {'error': f'Processing failed: {str(e)}'}

    def _parse_keywords(self, keywords: str) -> List[str]:
        """Parse comma-separated keywords"""
        logger.info(f"🔍 KEYWORD_PARSE: Starting with input: '{keywords}'")

        if not keywords:
            logger.info("🔍 KEYWORD_PARSE: Empty input, returning empty list")
            return []

        # Normalize full-width separators to half-width and split by multiple delimiters
        # Supported delimiters: comma(,，), semicolon(;；), newline(\n), whitespace blocks
        normalized = keywords.replace('\u3000', ' ')
        raw_parts = re.split(r"[,，;；\n]+|\s{2,}", normalized)
        logger.info(f"🔍 KEYWORD_PARSE: Raw split parts: {raw_parts}")

        # Clean, deduplicate while preserving order
        seen = set()
        keyword_list = []
        for part in raw_parts:
            k = part.strip()
            if k and k not in seen:
                seen.add(k)
                keyword_list.append(k)
        logger.info(f"🔍 KEYWORD_PARSE: Final parsed keywords: {keyword_list}")
        logger.info(f"🔍 KEYWORD_PARSE: Count: {len(keyword_list)}")

        return keyword_list

    def _extract_text_with_fallback(self, file_path: str) -> str:
        """Extract text using multiple fallback strategies with intelligent fallback"""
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
                        # SMART DETECTION: Check if text is meaningful (not binary garbage)
                        if self._is_meaningful_text(text):
                            logger.info(f"✅ {extractor.get_name()} extraction successful - meaningful text found")
                            return text
                        else:
                            logger.warning(f"⚠️ {extractor.get_name()} returned non-meaningful text (likely binary/PDF garbage)")
                            # Continue to next extractor (likely OCR)
                            continue
                    else:
                        logger.warning(f"⚠️ {extractor.get_name()} returned empty text")

                except Exception as e:
                    logger.warning(f"❌ {extractor.get_name()} extraction failed: {e}")
                    continue
            else:
                logger.debug(f"⏭️ {extractor.get_name()} not available")

        # If all extractors failed
        raise Exception("All text extraction methods failed")

    def _is_meaningful_text(self, text: str) -> bool:
        """Check if extracted text is meaningful (not binary garbage)"""
        if not text or len(text.strip()) == 0:
            return False

        # Remove whitespace for analysis
        clean_text = text.strip()

        # Check for PDF binary content indicators
        binary_indicators = [
            '%PDF-',  # PDF header
            'endobj', 'obj',  # PDF objects
            '/Type', '/Page', '/MediaBox',  # PDF operators
            '\x00', '\x01', '\x02', '\x03',  # Binary characters
        ]

        # If text contains PDF binary markers, it's likely garbage
        for indicator in binary_indicators:
            if indicator in clean_text[:1000]:  # Check first 1000 chars
                logger.info(f"🔍 DETECTED: Binary content indicator '{indicator}' - treating as non-meaningful")
                return False

        # Check if text has reasonable character distribution
        total_chars = len(clean_text)
        if total_chars == 0:
            return False

        # Count different character types
        chinese_chars = len(re.findall(r'[\u4e00-\u9fff]', clean_text))
        english_chars = len(re.findall(r'[a-zA-Z]', clean_text))
        digits = len(re.findall(r'\d', clean_text))
        punctuation = len(re.findall(r'[，。！？；：、\s]', clean_text))

        # Calculate meaningful character ratio
        meaningful_chars = chinese_chars + english_chars + digits + punctuation
        meaningful_ratio = meaningful_chars / total_chars

        logger.info(f"🔍 TEXT ANALYSIS: Total={total_chars}, Chinese={chinese_chars}, English={english_chars}, Digits={digits}, Punct={punctuation}, Ratio={meaningful_ratio:.2f}")

        # If less than 10% of characters are meaningful, likely garbage
        if meaningful_ratio < 0.1:
            logger.info(f"🔍 REJECTED: Low meaningful character ratio ({meaningful_ratio:.2f} < 0.1)")
            return False

        # If text is mostly ASCII control characters or binary
        if total_chars > 100:  # Only check for longer texts
            control_chars = len(re.findall(r'[\x00-\x1f\x7f-\x9f]', clean_text))
            control_ratio = control_chars / total_chars
            if control_ratio > 0.3:  # More than 30% control characters
                logger.info(f"🔍 REJECTED: High control character ratio ({control_ratio:.2f} > 0.3)")
                return False

        logger.info(f"🔍 ACCEPTED: Text appears meaningful (ratio: {meaningful_ratio:.2f})")
        return True

    def _extract_information(self, text: str, schema: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        """
        Run all available strategies and fuse the results for the best possible extraction.
        """
        logger.info(f"🎯 FUSION_EXTRACTION: Starting for schema: {schema}")
        self.memory_manager.cleanup()

        # --- Step 1: Gather results from all available strategies ---
        strategy_results = {}
        for strategy in self.resource_manager.get_available_strategies():
            try:
                logger.info(f"🧠 Running {strategy.name} strategy...")
                strategy_results[strategy.name] = strategy.extract(text, schema)
            except Exception as e:
                logger.error(f"⚠️ {strategy.name} strategy failed: {e}")
                strategy_results[strategy.name] = {}
        
        # --- Step 2: Fuse the results ---
        final_results = {}
        for key in schema:
            logger.info(f"--- Fusing results for keyword: '{key}' ---")
            candidates = []
            
            # Collect and log all candidates for the current key
            for strategy_name, results in strategy_results.items():
                if key in results:
                    logger.info(f"  Candidates from {strategy_name}: {results[key]}")
                    candidates.extend(results[key])
            
            if not candidates:
                logger.info(f"  No candidates found for '{key}'.")
                continue

            # Sort candidates by confidence score, highest first
            sorted_candidates = sorted(candidates, key=lambda x: x['confidence'], reverse=True)
            
            # --- Fusion Logic ---
            best_candidate = sorted_candidates[0]
            
            logger.info(f"  Best candidate for '{key}' is from '{best_candidate['source']}' with score {best_candidate['confidence']:.2f} and text '{best_candidate['text']}'")

            final_results[key] = [best_candidate]

        logger.info(f"✅ FUSION_EXTRACTION: Complete. Found {len(final_results)}/{len(schema)} entity types.")
        return final_results

    def _compile_results(self, file_path: str, text: str, extraction_results: Dict[str, List[Dict[str, Any]]], start_time: float, requested_keywords: List[str]) -> Dict[str, Any]:
        """Compile final results, simplifying the detailed extraction data for the final output."""
        logger.info(f"📊 COMPILATION: Starting result compilation")

        # Simplify the extraction results to just a list of strings for the final JSON
        simplified_results = {}
        for key, detailed_matches in extraction_results.items():
            # Get the text from each dict and remove duplicates
            seen = set()
            unique_texts = []
            if detailed_matches:
                for match in detailed_matches:
                    if match['text'] not in seen:
                        seen.add(match['text'])
                        unique_texts.append(match['text'])
            simplified_results[key] = unique_texts

        # Ensure all requested keywords are present in the final output, even if no results were found
        final_output = {key: simplified_results.get(key, []) for key in requested_keywords}

        # Calculate statistics
        total_entities = len(final_output)
        total_extractions = sum(len(values) for values in final_output.values())
        requested_count = len(requested_keywords) if requested_keywords else 0

        # Get memory stats
        memory_stats = self.memory_manager.get_memory_stats()

        result = {
            'file_path': file_path,
            'full_text': text[:1000] + "..." if len(text) > 1000 else text,
            'extracted_info': final_output,
            'processing_time': time.time() - start_time,
            'statistics': {
                'text_length': len(text),
                'entities_found': total_entities,
                'total_extractions': total_extractions,
                'success_rate': (total_entities / requested_count) if requested_count > 0 else 0
            },
            'memory_stats': memory_stats,
            'extraction_method': 'fusion_based'
        }

        logger.info(f"📊 COMPILATION: Final result created with {total_entities} entities")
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
