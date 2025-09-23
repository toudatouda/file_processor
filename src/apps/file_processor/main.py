import os
import sys
from flask import Blueprint, request, jsonify, render_template, current_app

# Define the blueprint
file_processor_bp = Blueprint(
    'file_processor_bp', 
    __name__,
    template_folder='templates',
    static_folder='static' 
)

# Add src to Python path for imports - adjust path for new location
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from core.uie_new import process_document

# Ensure the upload folder exists within the blueprint's context
upload_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads')
os.makedirs(upload_folder, exist_ok=True)

@file_processor_bp.route('/')
def index():
    """ Renders the main page for the file processor app. """
    return render_template('file_processor/index.html')

@file_processor_bp.route('/upload', methods=['POST'])
def upload_file():
    """ Handles file upload and keyword extraction. """
    if 'file' not in request.files or 'keywords' not in request.form:
        return jsonify({'error': 'Missing file or keywords'}), 400

    file = request.files['file']
    keywords_str = request.form['keywords']

    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400

    filepath = os.path.join(upload_folder, file.filename)
    file.save(filepath)

    try:
        extracted_data = process_document(filepath, keywords_str)
        response = {
            'status': 'success',
            'file_name': file.filename,
            'extracted_data': extracted_data
        }
        return jsonify(response)
    except Exception as e:
        current_app.logger.error(f"Error processing document: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500