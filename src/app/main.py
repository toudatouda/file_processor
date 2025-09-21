import os
import sys
from flask import Flask, request, jsonify, render_template

# Add src to Python path for imports
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# Import core modules - migrated to new UIE architecture
from core.uie_new import process_document
print("UIE module imported successfully (new architecture)")

app = Flask(__name__)
# Use a local uploads directory within the app folder instead of data/uploads
app.config['UPLOAD_FOLDER'] = 'uploads'
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

@app.route('/')
def index():
    return render_template('index.html')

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
        # 调用UIE模块处理文档
        extracted_data = process_document(filepath, keywords_str)

        # Debug logging
        print(f"🐛 Flask app - extracted_data text_length: {extracted_data.get('text_length', 'missing')}")
        print(f"🐛 Flask app - extraction_success: {extracted_data.get('extraction_success', 'missing')}")

        # 构建响应JSON对象
        response = {
            'status': 'success',
            'file_name': file.filename,
            'extracted_data': extracted_data
        }
        return jsonify(response)
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

if __name__ == '__main__':
    # This is the corrected line to run the Flask application.
    app.run(debug=True, port=9090)