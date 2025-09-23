import os
import sys
import logging
from flask import Flask, request, jsonify, render_template

# --- Comprehensive Startup Logging ---
log_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '..', 'app.log')
logging.basicConfig(level=logging.DEBUG, 
                    format='%(asctime)s - %(levelname)s - %(message)s',
                    handlers=[
                        logging.FileHandler(log_file),
                        logging.StreamHandler()
                    ])

logging.info("--- Starting Application ---")
logging.info(f"Python Executable: {sys.executable}")
logging.info(f"Python Path: {sys.path}")

try:
    # Add src to Python path for imports
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    logging.info("Successfully added 'src' to Python path.")

    # Import core modules - migrated to new UIE architecture
    from core.uie_new import process_document
    logging.info("UIE module imported successfully (new architecture).")

except ImportError as e:
    logging.error(f"Failed to import a required module: {e}", exc_info=True)
    sys.exit(1) # Exit if critical modules fail
except Exception as e:
    logging.error(f"An unexpected error occurred during startup: {e}", exc_info=True)
    sys.exit(1)

app = Flask(__name__)
# Use a local uploads directory within the app folder instead of data/uploads
app.config['UPLOAD_FOLDER'] = 'uploads'
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
logging.info("Flask app configured and upload folder created.")


@app.route('/')
def index():
    return render_template('index.html')

@app.route('/debug/keywords', methods=['POST'])
def debug_keywords():
    """Debug endpoint to test keyword processing directly"""
    data = request.get_json()
    keywords = data.get('keywords', '')
    test_text = data.get('text', '发票号码：INV-2024-001\n开票日期：2024年9月21日\n金额：1,000.00元')

    print(f"🐛 DEBUG ENDPOINT: Received keywords: {repr(keywords)}")
    print(f"🐛 DEBUG ENDPOINT: Test text: {repr(test_text[:50])}")

    # Create temp file
    import tempfile
    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False, encoding='utf-8') as f:
        f.write(test_text)
        temp_path = f.name

    try:
        result = process_document(temp_path, keywords)
        print(f"🐛 DEBUG ENDPOINT: Result keys: {list(result.keys())}")

        if 'extracted_info' in result:
            info = result['extracted_info']
            print(f"🐛 DEBUG ENDPOINT: Extracted info keys: {list(info.keys())}")
            print(f"🐛 DEBUG ENDPOINT: Number of keywords processed: {len(info)}")

        return jsonify({
            'success': True,
            'keywords_received': keywords,
            'keywords_count': len(keywords.split(',')) if keywords else 0,
            'result': result
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})
    finally:
        os.unlink(temp_path)

@app.route('/upload', methods=['POST'])
def upload_file():
    # 检查是否同时收到了文件和关键词
    if 'file' not in request.files or 'keywords' not in request.form:
        return jsonify({'error': '缺少文件或关键词'}), 400

    file = request.files['file']
    keywords_str = request.form['keywords']

    if file.filename == '':
        return jsonify({'error': '未选择文件'}), 400

    filepath = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
    file.save(filepath)

    try:
        # Debug keyword parsing - ENHANCED LOGGING
        logging.info(f"🎯 FLASK: Starting processing with keywords: '{keywords_str}'")
        logging.info(f"📝 FLASK: File received: {file.filename}")

        # CRITICAL: Debug the exact keywords being processed
        logging.debug(f"🔥 CRITICAL DEBUG: Raw keywords string: {repr(keywords_str)}")
        
        # 调用UIE模块处理文档
        extracted_data = process_document(filepath, keywords_str)

        # Enhanced debug logging
        logging.info(f"📊 FLASK: Processing complete")
        
        # 构建响应JSON对象
        response = {
            'status': 'success',
            'file_name': file.filename,
            'extracted_data': extracted_data
        }
        return jsonify(response)
    except Exception as e:
        logging.error("An error occurred during file processing:", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

if __name__ == '__main__':
    # This is the corrected line to run the Flask application.
    app.run(debug=True, port=9090)