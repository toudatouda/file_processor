from flask import Blueprint, render_template

# 1. Define a new blueprint for this app
text_summarizer_bp = Blueprint(
    'text_summarizer_bp',
    __name__,
    template_folder='templates',
    static_folder='static'
)

# 2. Define the routes for this app
@text_summarizer_bp.route('/')
def index():
    """
    This is the main page for the Text Summarizer app.
    """
    # This will look for 'summary.html' inside the 'templates' folder
    # of this blueprint (i.e., src/apps/text_summarizer/templates/summary.html)
    return render_template('summary.html')

# You can add more routes and logic here, like a '/summarize' POST route.
