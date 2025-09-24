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
                'name': '文件处理器',
                'description': '使用UIE从文档中提取关键词。',
                'url': '/file_processor'
            },
            {
                'name': '员工履历模型',
                'description': '工作经历路径及工作环建模。',
                'url': '/summarizer'
            }
        ]
        return render_template('index.html', apps=apps)

    return app
