#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中文PDF信息提取工具 - 优化版本
集成PDF处理、OCR识别和关键信息提取功能
添加GPU监控和重置功能，优化内存管理和批处理
"""

import os
import json
import logging
import gc
import time
import threading
from typing import List, Dict, Any, Optional, Tuple, Union
from pathlib import Path
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
import warnings

# 尝试导入GPU监控相关库
try:
    import torch
    import GPUtil
    TORCH_AVAILABLE = True
    GPU_MONITORING_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False
    GPU_MONITORING_AVAILABLE = False

# 尝试导入核心依赖
try:
    import pdf2image
    import paddleocr
    from paddlenlp import Taskflow
    import numpy as np
    from tqdm import tqdm
    DEPENDENCIES_AVAILABLE = True
except ImportError as e:
    DEPENDENCIES_AVAILABLE = False
    missing_deps = str(e)

from pprint import pprint

# 设置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# 全局配置
DEFAULT_CONFIG = {
    'ocr_confidence_threshold': 0.5,
    'max_text_length': 500,
    'batch_size': 4,
    'max_workers': 2,
    'memory_check_interval': 10,
    'gpu_memory_threshold': 0.8,
    'auto_gpu_reset': True,
    'use_cache': True,
    'cache_size': 128
}

class MemoryManager:
    """内存管理器 - 优化内存使用"""
    
    def __init__(self, max_memory_gb: float = 8.0):
        self.max_memory_gb = max_memory_gb
        self.memory_usage = []
        self._lock = threading.Lock()
    
    def check_memory_usage(self) -> float:
        """检查当前内存使用率"""
        try:
            import psutil
            memory = psutil.virtual_memory()
            return memory.percent / 100.0
        except ImportError:
            return 0.0
    
    def should_cleanup(self) -> bool:
        """判断是否需要清理内存"""
        usage = self.check_memory_usage()
        with self._lock:
            self.memory_usage.append(usage)
            # 只保留最近10次记录
            if len(self.memory_usage) > 10:
                self.memory_usage.pop(0)
        
        return usage > 0.8  # 80%阈值
    
    def cleanup(self):
        """清理内存"""
        gc.collect()
        if TORCH_AVAILABLE and torch.cuda.is_available():
            torch.cuda.empty_cache()
        logger.info("内存清理完成")

class GPUManager:
    """GPU资源管理器 - 优化版本"""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config if config is not None else DEFAULT_CONFIG
        self.torch_available = TORCH_AVAILABLE
        self.gpu_monitoring_available = GPU_MONITORING_AVAILABLE
        self._gpu_info_cache = {}
        self._cache_time = 0
        self._cache_duration = 5  # 缓存5秒
        
    @lru_cache(maxsize=1)
    def get_gpu_count(self) -> int:
        """获取GPU数量（缓存）"""
        if self.torch_available and torch.cuda.is_available():
            return torch.cuda.device_count()
        return 0
    
    def get_gpu_info(self, force_refresh: bool = False) -> Dict[str, Any]:
        """获取GPU信息（带缓存）"""
        current_time = time.time()
        
        # 检查缓存是否有效
        if not force_refresh and current_time - self._cache_time < self._cache_duration:
            return self._gpu_info_cache
        
        gpu_info = {
            'available': False,
            'count': 0,
            'memory_info': [],
            'utilization': [],
            'timestamp': current_time
        }
        
        if self.torch_available:
            gpu_info['available'] = torch.cuda.is_available()
            gpu_info['count'] = self.get_gpu_count()
            
            if gpu_info['available']:
                for i in range(gpu_info['count']):
                    try:
                        # 获取内存信息
                        total_memory = torch.cuda.get_device_properties(i).total_memory
                        allocated_memory = torch.cuda.memory_allocated(i)
                        cached_memory = torch.cuda.memory_reserved(i)
                        
                        gpu_info['memory_info'].append({
                            'device': i,
                            'total_memory_gb': total_memory / 1024**3,
                            'allocated_memory_gb': allocated_memory / 1024**3,
                            'cached_memory_gb': cached_memory / 1024**3,
                            'free_memory_gb': (total_memory - allocated_memory) / 1024**3,
                            'memory_usage_ratio': allocated_memory / total_memory
                        })
                    except Exception as e:
                        logger.warning(f"获取GPU {i} 内存信息失败: {e}")
        
        # 使用GPUtil获取GPU利用率
        if self.gpu_monitoring_available:
            try:
                gpus = GPUtil.getGPUs()
                for gpu in gpus:
                    gpu_info['utilization'].append({
                        'device': gpu.id,
                        'name': gpu.name,
                        'load': gpu.load * 100,  # 转换为百分比
                        'memory_util': gpu.memoryUtil * 100,
                        'temperature': gpu.temperature
                    })
            except Exception as e:
                logger.warning(f"获取GPU利用率失败: {e}")
        
        # 更新缓存
        self._gpu_info_cache = gpu_info
        self._cache_time = current_time
        
        return gpu_info
    
    def check_gpu_memory(self, threshold: Optional[float] = None) -> bool:
        """检查GPU内存使用情况（优化版本）"""
        if not self.torch_available or not torch.cuda.is_available():
            return True
        
        threshold = threshold if threshold is not None else self.config['gpu_memory_threshold']
        gpu_info = self.get_gpu_info()
        
        if not gpu_info['available']:
            return True
        
        for mem_info in gpu_info['memory_info']:
            if mem_info['memory_usage_ratio'] > threshold:
                logger.warning(f"GPU {mem_info['device']} 内存使用率 {mem_info['memory_usage_ratio']:.1%} 超过阈值 {threshold:.1%}")
                return False
        
        return True
    
    def reset_gpu_memory(self, device_id: Optional[int] = None, force: bool = False):
        """重置GPU内存（优化版本）"""
        if not self.torch_available:
            logger.warning("PyTorch不可用，无法重置GPU内存")
            return
        
        if not torch.cuda.is_available():
            logger.warning("CUDA不可用，无法重置GPU内存")
            return
        
        try:
            if device_id is not None:
                with torch.cuda.device(device_id):
                    torch.cuda.empty_cache()
                    torch.cuda.synchronize()
                logger.info(f"GPU {device_id} 内存已重置")
            else:
                # 重置所有GPU
                for i in range(torch.cuda.device_count()):
                    with torch.cuda.device(i):
                        torch.cuda.empty_cache()
                        torch.cuda.synchronize()
                logger.info("所有GPU内存已重置")
                
            # 强制垃圾回收
            gc.collect()
            
            # 清除缓存
            if force:
                self._gpu_info_cache = {}
                self._cache_time = 0
            
        except Exception as e:
            logger.error(f"GPU内存重置失败: {e}")
    
    def print_gpu_status(self, detailed: bool = False):
        """打印GPU状态（优化版本）"""
        gpu_info = self.get_gpu_info()
        
        print("\n" + "="*50)
        print("🚀 GPU状态信息")
        print("="*50)
        
        if not gpu_info['available']:
            print("❌ GPU不可用")
            return
        
        print(f"✅ 检测到 {gpu_info['count']} 个GPU设备")
        
        # 打印内存信息
        if gpu_info['memory_info']:
            print("\n📊 GPU内存使用情况:")
            for mem_info in gpu_info['memory_info']:
                print(f"  GPU {mem_info['device']}:")
                print(f"    总内存: {mem_info['total_memory_gb']:.2f} GB")
                print(f"    已分配: {mem_info['allocated_memory_gb']:.2f} GB")
                print(f"    已缓存: {mem_info['cached_memory_gb']:.2f} GB")
                print(f"    可用: {mem_info['free_memory_gb']:.2f} GB")
                print(f"    使用率: {mem_info['memory_usage_ratio']:.1%}")
        
        # 打印利用率信息
        if gpu_info['utilization'] and detailed:
            print("\n⚡ GPU利用率:")
            for util_info in gpu_info['utilization']:
                print(f"  {util_info['name']} (GPU {util_info['device']}):")
                print(f"    计算利用率: {util_info['load']:.1f}%")
                print(f"    内存利用率: {util_info['memory_util']:.1f}%")
                print(f"    温度: {util_info['temperature']}°C")

class BatchProcessor:
    """批处理器 - 优化批量处理"""
    
    def __init__(self, max_workers: int = 2, batch_size: int = 4):
        self.max_workers = max_workers
        self.batch_size = batch_size
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
    
    def process_batch(self, items: List, process_func, desc: str = "处理批次") -> List:
        """批量处理项目"""
        results = []
        
        with tqdm(total=len(items), desc=desc, unit="项") as pbar:
            # 分批处理
            for i in range(0, len(items), self.batch_size):
                batch = items[i:i + self.batch_size]
                
                # 提交任务
                futures = []
                for item in batch:
                    future = self.executor.submit(process_func, item)
                    futures.append(future)
                
                # 收集结果
                for future in as_completed(futures):
                    try:
                        result = future.result()
                        results.append(result)
                    except Exception as e:
                        logger.error(f"批处理任务失败: {e}")
                        results.append(None)
                    finally:
                        pbar.update(1)
        
        return results
    
    def close(self):
        """关闭执行器"""
        self.executor.shutdown(wait=True)

class PDFInfoExtractor:
    """中文PDF信息提取器 - 优化版本"""
    
    def __init__(self, 
                 ocr_lang: str = 'ch',
                 uie_model: str = 'uie-base',
                 use_gpu: bool = True,
                 auto_gpu_reset: bool = True,
                 gpu_memory_threshold: float = 0.8,
                 show_progress: bool = True,
                 config: Optional[Dict[str, Any]] = None):
        """
        初始化PDF信息提取器
        
        Args:
            ocr_lang: OCR语言设置，默认中文
            uie_model: UIE模型选择
            use_gpu: 是否使用GPU
            auto_gpu_reset: 是否自动重置GPU内存
            gpu_memory_threshold: GPU内存使用阈值，超过此值会自动重置
            show_progress: 是否显示进度条
            config: 配置字典
        """
        # 检查依赖
        if not DEPENDENCIES_AVAILABLE:
            raise ImportError(f"缺少必要依赖: {missing_deps}\n请运行: pip install pdf2image paddleocr paddlenlp numpy tqdm")
        
        # 合并配置
        self.config = DEFAULT_CONFIG.copy()
        if config:
            self.config.update(config)
        
        self.use_gpu = use_gpu and TORCH_AVAILABLE
        self.ocr_lang = ocr_lang
        self.uie_model = uie_model
        self.auto_gpu_reset = auto_gpu_reset
        self.gpu_memory_threshold = gpu_memory_threshold
        self.show_progress = show_progress
        
        # 初始化管理器
        self.gpu_manager = GPUManager(self.config)
        self.memory_manager = MemoryManager()
        self.batch_processor = BatchProcessor(
            max_workers=self.config['max_workers'],
            batch_size=self.config['batch_size']
        )
        
        # 初始化计数器
        self._memory_check_counter = 0
        self._last_memory_check = 0
        
        # 打印初始GPU状态
        if self.use_gpu:
            self.gpu_manager.print_gpu_status()
        
        # 初始化OCR
        logger.info("正在初始化PaddleOCR...")
        if self.show_progress:
            with tqdm(total=1, desc="🔧 初始化OCR模型", unit="step") as pbar:
                ocr_use_gpu = self.use_gpu and torch.cuda.is_available() if TORCH_AVAILABLE else False
                self.ocr = paddleocr.PaddleOCR(
                    use_textline_orientation=True, 
                    lang=ocr_lang,
                    use_gpu=ocr_use_gpu
                )
                pbar.update(1)
        else:
            ocr_use_gpu = self.use_gpu and torch.cuda.is_available() if TORCH_AVAILABLE else False
            self.ocr = paddleocr.PaddleOCR(
                use_textline_orientation=True, 
                lang=ocr_lang,
                use_gpu=ocr_use_gpu
            )
        
        # UIE模型将在需要时初始化
        self.ie_model = None
        
        logger.info("PDF信息提取器初始化完成")
    
    def _check_memory_periodically(self):
        """定期检查内存使用情况"""
        self._memory_check_counter += 1
        current_time = time.time()
        
        # 每隔一定次数检查一次内存
        if (self._memory_check_counter % self.config['memory_check_interval'] == 0 or 
            current_time - self._last_memory_check > 30):  # 或超过30秒
            
            self._last_memory_check = current_time
            
            # 检查系统内存
            if self.memory_manager.should_cleanup():
                logger.info("系统内存使用率过高，执行清理...")
                self.memory_manager.cleanup()
            
            # 检查GPU内存
            if self.use_gpu and not self.gpu_manager.check_gpu_memory(self.gpu_memory_threshold):
                if self.auto_gpu_reset:
                    logger.info("GPU内存使用率过高，自动重置...")
                    self.gpu_manager.reset_gpu_memory()
    
    def pdf_to_images(self, pdf_path: str, dpi: int = 300) -> List:
        """
        将PDF转换为图片（优化版本）
        
        Args:
            pdf_path: PDF文件路径
            dpi: 图片分辨率
            
        Returns:
            图片列表
        """
        logger.info(f"正在将PDF转换为图片: {pdf_path}")
        try:
            if self.show_progress:
                with tqdm(total=1, desc="📄 转换PDF为图片", unit="file") as pbar:
                    images = pdf2image.convert_from_path(pdf_path, dpi=dpi)
                    pbar.update(1)
                    pbar.set_postfix({"页数": len(images)})
            else:
                images = pdf2image.convert_from_path(pdf_path, dpi=dpi)
            
            logger.info(f"成功转换 {len(images)} 页")
            return images
        except Exception as e:
            logger.error(f"PDF转换失败: {e}")
            raise
    
    def _process_single_image(self, args: Tuple) -> Tuple[int, str]:
        """处理单张图片（用于批处理）"""
        i, image = args
        
        try:
            # 将PIL图像转换为numpy数组
            image_array = np.array(image)
            
            # PaddleOCR识别
            result = self.ocr.ocr(image_array, cls=True)
            
            page_text = []
            if result and result[0]:
                for line in result[0]:
                    if line and len(line) > 1:
                        text = line[1][0]  # 提取文本内容
                        confidence = line[1][1]  # 提取置信度
                        if confidence > self.config['ocr_confidence_threshold']:
                            page_text.append(text)
            
            page_content = '\n'.join(page_text)
            return i, page_content
            
        except Exception as e:
            logger.warning(f"第{i+1}页OCR识别失败: {e}")
            return i, ""
    
    def ocr_images(self, images: List) -> str:
        """
        对图片进行OCR识别（优化版本）
        
        Args:
            images: 图片列表
            
        Returns:
            识别的文本
        """
        logger.info("正在进行OCR识别...")
        all_text = []
        
        # 准备批处理数据
        image_data = [(i, image) for i, image in enumerate(images)]
        
        # 处理图片OCR识别
        if self.show_progress:
            # 使用进度条模式
            with tqdm(total=len(images), desc="🔍 OCR文字识别", unit="页") as pbar:
                for i in range(0, len(image_data), self.config['batch_size']):
                    batch = image_data[i:i + self.config['batch_size']]
                    
                    # 检查内存
                    self._check_memory_periodically()
                    
                    # 处理批次
                    for j, image_item in enumerate(batch):
                        try:
                            page_idx, page_content = self._process_single_image(image_item)
                            
                            if page_content.strip():
                                all_text.append(f"=== 第{page_idx+1}页 ===\n{page_content}")
                            
                            # 更新进度条信息
                            chars_found = len(page_content)
                            pbar.set_postfix({
                                "当前页字符": chars_found,
                                "总字符数": sum(len(text) for text in all_text)
                            })
                            pbar.update(1)
                                
                        except Exception as e:
                            logger.warning(f"第{image_item[0]+1}页OCR识别失败: {e}")
                            pbar.set_postfix({"状态": "识别失败"})
                            pbar.update(1)
                            continue
        else:
            # 普通模式
            for i, image_item in enumerate(image_data):
                logger.info(f"正在处理第 {i+1}/{len(image_data)} 页")
                
                # 检查内存
                self._check_memory_periodically()
                
                try:
                    page_idx, page_content = self._process_single_image(image_item)
                    
                    if page_content.strip():
                        all_text.append(f"=== 第{page_idx+1}页 ===\n{page_content}")
                        
                except Exception as e:
                    logger.warning(f"第{page_idx+1}页OCR识别失败: {e}")
                    continue
        
        full_text = '\n\n'.join(all_text)
        logger.info(f"OCR识别完成，共识别 {len(full_text)} 个字符")
        return full_text
    
    def initialize_uie(self, schema: List[str]):
        """
        初始化UIE模型（优化版本）
        
        Args:
            schema: 提取的信息类型列表
        """
        if self.ie_model is None:
            logger.info(f"正在初始化UIE模型: {self.uie_model}")
            
            # 检查内存
            self._check_memory_periodically()
            
            # 设置设备
            device = 'gpu' if self.use_gpu and torch.cuda.is_available() else 'cpu'
            
            if self.show_progress:
                with tqdm(total=1, desc="🤖 初始化UIE模型", unit="model") as pbar:
                    self.ie_model = Taskflow(
                        'information_extraction', 
                        schema=schema, 
                        model=self.uie_model,
                        device=device
                    )
                    pbar.update(1)
                    pbar.set_postfix({"设备": device, "模式": len(schema)})
            else:
                self.ie_model = Taskflow(
                    'information_extraction', 
                    schema=schema, 
                    model=self.uie_model,
                    device=device
                )
            
            logger.info(f"UIE模型初始化完成，使用设备: {device}")
    
    def _process_text_chunk(self, args: Tuple) -> Dict[str, Any]:
        """处理文本块（用于批处理）"""
        chunk_idx, chunk = args
        
        try:
            if chunk.strip() and self.ie_model is not None:
                result = self.ie_model(chunk)
                if result and result[0]:
                    return result[0]
        except Exception as e:
            logger.warning(f"文本块 {chunk_idx} 处理失败: {e}")
        
        return {}
    
    def extract_information(self, text: str, schema: List[str]) -> Dict[str, Any]:
        """
        使用UIE提取关键信息（优化版本）
        
        Args:
            text: 输入文本
            schema: 提取的信息类型
            
        Returns:
            提取的信息
        """
        # 如果没有提供schema，使用默认的提取模式
        if not schema:
            schema = [
                "公司名称", "企业名称", "单位名称",
                "负责人", "联系人", "责任人", "法定代表人",
                "电话", "手机", "联系电话", "移动电话",
                "邮箱", "电子邮件", "Email",
                "地址", "注册地址", "办公地址", "联系地址",
                "日期", "时间", "截止日期", "有效期",
                "金额", "价格", "费用", "成本",
                "证件号", "身份证号", "营业执照号", "税号",
                "项目名称", "合同名称", "产品名称"
            ]
            logger.info("使用默认提取模式，包含：公司信息、联系人、联系方式、地址、日期、金额、证件号等")
        
        logger.info("正在提取关键信息...")
        
        # 初始化UIE模型
        self.initialize_uie(schema)
        
        try:
            # 分段处理长文本
            max_length = self.config['max_text_length']
            text_chunks = [text[i:i+max_length] for i in range(0, len(text), max_length)]
            
            all_results = []
            
            # 准备批处理数据
            chunk_data = [(i, chunk) for i, chunk in enumerate(text_chunks)]
            
            # 处理文本分块信息提取
            if self.show_progress:
                # 使用进度条模式
                with tqdm(total=len(text_chunks), desc="🧠 信息提取", unit="段") as pbar:
                    for i in range(0, len(chunk_data), self.config['batch_size']):
                        batch = chunk_data[i:i + self.config['batch_size']]
                        
                        # 检查内存
                        self._check_memory_periodically()
                        
                        # 处理批次
                        for chunk_item in batch:
                            try:
                                result = self._process_text_chunk(chunk_item)
                                if result:
                                    all_results.append(result)
                                    
                                    # 更新进度条信息
                                    extracted_count = sum(len(v) for v in result.values() if v)
                                    pbar.set_postfix({
                                        "本段提取": extracted_count,
                                        "总提取数": len(all_results)
                                    })
                                
                                pbar.update(1)
                            except Exception as e:
                                logger.warning(f"文本块处理失败: {e}")
                                pbar.update(1)
            else:
                # 普通模式
                for i, chunk_item in enumerate(chunk_data):
                    if chunk_item[1].strip():
                        logger.info(f"正在处理文本段 {i+1}/{len(chunk_data)}")
                        
                        # 检查内存
                        self._check_memory_periodically()
                        
                        result = self._process_text_chunk(chunk_item)
                        if result:
                            all_results.append(result)
            
            # 合并结果
            merged_result = self._merge_extraction_results(all_results, schema)
            logger.info("关键信息提取完成")
            return merged_result
            
        except Exception as e:
            logger.error(f"信息提取失败: {e}")
            raise
    
    def _merge_extraction_results(self, results: List[Dict], schema: List[str]) -> Dict[str, Any]:
        """
        合并多个提取结果（优化版本）
        
        Args:
            results: 提取结果列表
            schema: 信息类型列表
            
        Returns:
            合并后的结果
        """
        merged = {}
        
        for key in schema:
            merged[key] = []
            
        for result in results:
            for key in schema:
                if key in result and result[key]:
                    merged[key].extend(result[key])
        
        # 去重和清理
        for key in merged:
            if merged[key]:
                # 去重，保留置信度最高的
                seen_texts = set()
                unique_items = []
                for item in merged[key]:
                    if item['text'] not in seen_texts:
                        seen_texts.add(item['text'])
                        unique_items.append(item)
                merged[key] = sorted(unique_items, key=lambda x: x.get('probability', 0), reverse=True)
        
        return merged
    
    def process_pdf(self, 
                   pdf_path: str, 
                   schema: List[str],
                   output_path: Optional[str] = None,
                   show_gpu_stats: bool = True) -> Dict[str, Any]:
        """
        处理PDF文件并提取信息（优化版本）
        
        Args:
            pdf_path: PDF文件路径
            schema: 提取的信息类型
            output_path: 输出文件路径（可选）
            show_gpu_stats: 是否显示GPU统计信息
            
        Returns:
            提取的信息
        """
        logger.info(f"开始处理PDF文件: {pdf_path}")
        start_time = time.time()
        
        # 显示初始GPU状态
        if show_gpu_stats and self.use_gpu:
            print("\n📊 处理前GPU状态:")
            self.gpu_manager.print_gpu_status()
        
        # 创建总体进度条
        if self.show_progress:
            total_steps = 3  # PDF转换、OCR识别、信息提取
            overall_progress = tqdm(total=total_steps, desc="📋 总体进度", unit="步骤", position=0)
        
        try:
            # 1. PDF转图片
            if self.show_progress:
                overall_progress.set_description("📋 步骤1/3: PDF转换")
            images = self.pdf_to_images(pdf_path)
            if self.show_progress:
                overall_progress.update(1)
            
            # 2. OCR识别
            if self.show_progress:
                overall_progress.set_description("📋 步骤2/3: OCR识别")
            text = self.ocr_images(images)
            if self.show_progress:
                overall_progress.update(1)
            
            # 3. 信息提取
            if self.show_progress:
                overall_progress.set_description("📋 步骤3/3: 信息提取")
            extracted_info = self.extract_information(text, schema)
            if self.show_progress:
                overall_progress.update(1)
                overall_progress.set_description("✅ 处理完成")
                overall_progress.close()
            
        except Exception as e:
            if self.show_progress:
                overall_progress.close()
            raise e
        
        # 4. 准备结果
        result = {
            'pdf_file': pdf_path,
            'ocr_text': text,
            'extracted_info': extracted_info,
            'schema': schema,
            'processing_time': time.time() - start_time,
            'gpu_info': self.gpu_manager.get_gpu_info() if self.use_gpu else None,
            'statistics': {
                'total_pages': len(images),
                'total_characters': len(text),
                'extracted_items': sum(len(v) for v in extracted_info.values() if v)
            }
        }
        
        # 5. 保存结果（如果指定了输出路径）
        if output_path:
            if self.show_progress:
                with tqdm(total=1, desc="💾 保存结果", unit="file") as pbar:
                    self.save_results(result, output_path)
                    pbar.update(1)
            else:
                self.save_results(result, output_path)
        
        # 显示最终GPU状态
        if show_gpu_stats and self.use_gpu:
            print("\n📊 处理后GPU状态:")
            self.gpu_manager.print_gpu_status()
        
        # 最终GPU清理
        if self.auto_gpu_reset and self.use_gpu:
            self._auto_reset_gpu()
        
        logger.info(f"PDF处理完成，总耗时: {result['processing_time']:.2f}秒")
        return result
    
    def process_multiple_pdfs(self, 
                            pdf_paths: List[str], 
                            schema: List[str],
                            output_dir: Optional[str] = None,
                            max_workers: int = 2) -> List[Dict[str, Any]]:
        """
        批量处理多个PDF文件（新功能）
        
        Args:
            pdf_paths: PDF文件路径列表
            schema: 提取的信息类型
            output_dir: 输出目录（可选）
            max_workers: 最大工作线程数
            
        Returns:
            处理结果列表
        """
        logger.info(f"开始批量处理 {len(pdf_paths)} 个PDF文件")
        
        results = []
        failed_files = []
        
        if self.show_progress:
            with tqdm(total=len(pdf_paths), desc="📚 批量处理", unit="文件") as pbar:
                for pdf_path in pdf_paths:
                    try:
                        # 确定输出路径
                        output_path = None
                        if output_dir:
                            filename = Path(pdf_path).stem
                            output_path = Path(output_dir) / f"{filename}_extraction.json"
                        
                        # 处理单个文件
                        result = self.process_pdf(
                            pdf_path=pdf_path,
                            schema=schema,
                            output_path=str(output_path) if output_path else None,
                            show_gpu_stats=False
                        )
                        
                        results.append(result)
                        pbar.set_postfix({"状态": "成功", "文件": Path(pdf_path).name})
                        
                    except Exception as e:
                        logger.error(f"处理文件 {pdf_path} 失败: {e}")
                        failed_files.append((pdf_path, str(e)))
                        pbar.set_postfix({"状态": "失败", "文件": Path(pdf_path).name})
                    
                    finally:
                        pbar.update(1)
                        
                        # 每个文件处理后清理内存
                        if self.auto_gpu_reset:
                            self._auto_reset_gpu()
        else:
            for pdf_path in pdf_paths:
                try:
                    # 确定输出路径
                    output_path = None
                    if output_dir:
                        filename = Path(pdf_path).stem
                        output_path = Path(output_dir) / f"{filename}_extraction.json"
                    
                    # 处理单个文件
                    result = self.process_pdf(
                        pdf_path=pdf_path,
                        schema=schema,
                        output_path=str(output_path) if output_path else None,
                        show_gpu_stats=False
                    )
                    
                    results.append(result)
                    logger.info(f"✅ {pdf_path} 处理完成")
                    
                except Exception as e:
                    logger.error(f"处理文件 {pdf_path} 失败: {e}")
                    failed_files.append((pdf_path, str(e)))
                
                finally:
                    # 每个文件处理后清理内存
                    if self.auto_gpu_reset:
                        self._auto_reset_gpu()
        
        # 生成批量处理报告
        batch_report = {
            'total_files': len(pdf_paths),
            'successful_files': len(results),
            'failed_files': len(failed_files),
            'failed_details': failed_files,
            'total_processing_time': sum(r.get('processing_time', 0) for r in results),
            'average_processing_time': sum(r.get('processing_time', 0) for r in results) / len(results) if results else 0
        }
        
        logger.info(f"批量处理完成: {batch_report['successful_files']}/{batch_report['total_files']} 成功")
        
        # 保存批量处理报告
        if output_dir and failed_files:
            report_path = Path(output_dir) / "batch_processing_report.json"
            with open(report_path, 'w', encoding='utf-8') as f:
                json.dump(batch_report, f, ensure_ascii=False, indent=2)
            logger.info(f"批量处理报告已保存到: {report_path}")
        
        return results
    
    def save_results(self, result: Dict[str, Any], output_path: str):
        """
        保存提取结果（优化版本）
        
        Args:
            result: 提取结果
            output_path: 输出文件路径
        """
        logger.info(f"正在保存结果到: {output_path}")
        
        # 创建输出目录
        output_dir = Path(output_path).parent
        output_dir.mkdir(parents=True, exist_ok=True)
        
        # 处理不可序列化的对象
        save_result = result.copy()
        if 'gpu_info' in save_result and save_result['gpu_info']:
            # GPU信息可能包含不可序列化的对象，转换为字符串
            save_result['gpu_info'] = json.loads(json.dumps(save_result['gpu_info'], default=str))
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(save_result, f, ensure_ascii=False, indent=2)
        
        logger.info("结果保存完成")
    
    def print_results(self, result: Dict[str, Any]):
        """
        打印提取结果（优化版本）
        
        Args:
            result: 提取结果
        """
        print("\n" + "="*50)
        print("📄 PDF信息提取结果")
        print("="*50)
        
        print(f"\n📄 文件: {result['pdf_file']}")
        print(f"⏱️ 处理时间: {result.get('processing_time', 0):.2f}秒")
        
        # 显示统计信息
        if 'statistics' in result:
            stats = result['statistics']
            print(f"📊 统计信息:")
            print(f"  • 总页数: {stats.get('total_pages', 0)}")
            print(f"  • 识别字符数: {stats.get('total_characters', 0)}")
            print(f"  • 提取信息条数: {stats.get('extracted_items', 0)}")
        
        print(f"\n🔍 提取的信息:")
        for key, values in result['extracted_info'].items():
            print(f"\n📌 {key}:")
            if values:
                for item in values:
                    confidence = item.get('probability', 0)
                    print(f"  • {item['text']} (置信度: {confidence:.2f})")
            else:
                print("  • 未找到相关信息")
    
    def _auto_reset_gpu(self):
        """自动重置GPU内存（优化版本）"""
        if self.auto_gpu_reset and self.use_gpu:
            logger.info("自动重置GPU内存...")
            self.gpu_manager.reset_gpu_memory()
    
    def reset_gpu(self):
        """手动重置GPU（优化版本）"""
        if self.use_gpu:
            self.gpu_manager.reset_gpu_memory(force=True)
        else:
            logger.warning("GPU未启用，无法重置")
    
    def get_gpu_status(self) -> Dict[str, Any]:
        """获取GPU状态（优化版本）"""
        return self.gpu_manager.get_gpu_info()
    
    def cleanup(self):
        """清理资源"""
        try:
            # 关闭批处理器
            self.batch_processor.close()
            
            # 清理内存
            self.memory_manager.cleanup()
            
            # 重置GPU
            if self.use_gpu:
                self.gpu_manager.reset_gpu_memory(force=True)
            
            logger.info("资源清理完成")
            
        except Exception as e:
            logger.error(f"资源清理失败: {e}")
    
    def __enter__(self):
        """上下文管理器入口"""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """上下文管理器出口"""
        self.cleanup()


def main():
    """主函数（优化版本）"""
    parser = argparse.ArgumentParser(description='中文PDF信息提取工具 - 优化版本')
    parser.add_argument('--pdf_path', type=str, help='PDF文件路径（单个文件）')
    parser.add_argument('--pdf_dir', type=str, help='PDF文件目录（批量处理）')
    parser.add_argument('--schema', type=str, nargs='+', 
                       default=['公司名称', '项目名称', '金额', '日期', '负责人'],
                       help='要提取的信息类型')
    parser.add_argument('--output_path', type=str, help='输出文件路径')
    parser.add_argument('--output_dir', type=str, help='输出目录（批量处理）')
    parser.add_argument('--uie_model', type=str, default='uie-base', 
                       choices=['uie-base', 'uie-medium', 'uie-mini', 'uie-nano'],
                       help='UIE模型选择')
    parser.add_argument('--use_gpu', action='store_true', help='使用GPU加速')
    parser.add_argument('--auto_gpu_reset', action='store_true', default=True, help='自动重置GPU内存')
    parser.add_argument('--gpu_memory_threshold', type=float, default=0.8, help='GPU内存使用阈值')
    parser.add_argument('--show_gpu_stats', action='store_true', default=True, help='显示GPU统计信息')
    parser.add_argument('--show_progress', action='store_true', default=True, help='显示进度条')
    parser.add_argument('--quiet', '-q', action='store_true', help='静默模式，不显示进度条')
    parser.add_argument('--batch_size', type=int, default=4, help='批处理大小')
    parser.add_argument('--max_workers', type=int, default=2, help='最大工作线程数')
    parser.add_argument('--config', type=str, help='配置文件路径')
    
    args = parser.parse_args()
    
    # 静默模式覆盖进度条设置
    if args.quiet:
        args.show_progress = False
    
    # 加载配置文件
    config = DEFAULT_CONFIG.copy()
    if args.config and os.path.exists(args.config):
        try:
            with open(args.config, 'r', encoding='utf-8') as f:
                user_config = json.load(f)
                config.update(user_config)
        except Exception as e:
            logger.warning(f"加载配置文件失败: {e}")
    
    # 更新配置
    config.update({
        'batch_size': args.batch_size,
        'max_workers': args.max_workers,
        'gpu_memory_threshold': args.gpu_memory_threshold
    })
    
    try:
        # 使用上下文管理器创建提取器
        with PDFInfoExtractor(
            uie_model=args.uie_model,
            use_gpu=args.use_gpu,
            auto_gpu_reset=args.auto_gpu_reset,
            gpu_memory_threshold=args.gpu_memory_threshold,
            show_progress=args.show_progress,
            config=config
        ) as extractor:
            
            if args.pdf_dir:
                # 批量处理模式
                pdf_dir = Path(args.pdf_dir)
                if not pdf_dir.exists():
                    raise FileNotFoundError(f"目录不存在: {args.pdf_dir}")
                
                pdf_files = list(pdf_dir.glob("*.pdf"))
                if not pdf_files:
                    raise FileNotFoundError(f"目录中没有找到PDF文件: {args.pdf_dir}")
                
                results = extractor.process_multiple_pdfs(
                    pdf_paths=[str(f) for f in pdf_files],
                    schema=args.schema,
                    output_dir=args.output_dir,
                    max_workers=args.max_workers
                )
                
                print(f"\n🎉 批量处理完成，共处理 {len(results)} 个文件")
                
            elif args.pdf_path:
                # 单个文件处理模式
                result = extractor.process_pdf(
                    pdf_path=args.pdf_path,
                    schema=args.schema,
                    output_path=args.output_path,
                    show_gpu_stats=args.show_gpu_stats
                )
                
                # 打印结果
                extractor.print_results(result)
                
            else:
                print("❌ 请指定 --pdf_path 或 --pdf_dir 参数")
                parser.print_help()
        
    except ImportError as e:
        print(f"❌ 依赖缺失: {e}")
        print("\n📦 请安装必要依赖:")
        print("pip install pdf2image paddleocr paddlenlp numpy torch GPUtil tqdm rich psutil")
        
    except Exception as e:
        logger.error(f"程序执行失败: {e}")
        raise


if __name__ == "__main__":
    main() 