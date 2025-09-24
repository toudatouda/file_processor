import os
from flask import Flask, render_template
from src.blueprints.file_processor.main import file_processor_bp
from src.blueprints.text_summarizer.main import text_summarizer_bp

def create_app():
    """
    Application factory to create and configure the Flask app.
    """
    app = Flask(__name__, template_folder='../templates')
    
    # Configure a secret key for session management etc.
    app.config['SECRET_KEY'] = os.urandom(24)
    
    # Register the blueprint for the file processor app
    app.register_blueprint(file_processor_bp, url_prefix='/file_processor')
    # Register the new blueprint for the text summarizer app
    app.register_blueprint(text_summarizer_bp, url_prefix='/summarizer')

    @app.route('/')
    def index():
        """
        Serves the main index page which lists all available apps.
        """
        apps = [
            {
                'name': 'File Processor',
                'description': 'Extracts keywords from documents using UIE.',
                'url': '/file_processor'
            },
            {
                'name': 'Text Summarizer',
                'description': 'A new app to summarize long texts.',
                'url': '/summarizer'
            }
        ]
        return render_template('index.html', apps=apps)

    return app
