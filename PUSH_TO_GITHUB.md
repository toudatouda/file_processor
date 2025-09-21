# 🚀 GitHub CLI Commands for Repository Setup

This file contains ready-to-use GitHub CLI commands to create your repository and push your code.

## 📋 Prerequisites

Install GitHub CLI if you haven't already:
```bash
# macOS
brew install gh

# Windows (with winget)
winget install GitHub.cli

# Ubuntu/Debian
sudo apt install gh

# Or download from: https://cli.github.com/
```

## 🔧 Step 1: Login to GitHub

```bash
# Login to GitHub CLI (web browser authentication)
gh auth login

# Or login with token (if you have a personal access token)
gh auth login --with-token < your-token.txt
```

## 🎯 Step 2: Create Repository

Choose your preferred repository name and run the corresponding command:

### Option A: Primary Recommendation
```bash
# Create repository with full configuration
gh repo create paddle-document-processor \
  --description "Intelligent document processing with Paddle OCR & UIE for PDF, DOCX, and image files" \
  --public \
  --disable-wiki=false \
  --disable-issues=false
```

### Option B: Alternative Names
```bash
# Alternative name options
gh repo create paddle-doc-extractor \
  --description "AI-powered document extraction using Paddle OCR and UIE" \
  --public

gh repo create intelligent-doc-processor \
  --description "Intelligent document processing system with OCR and information extraction" \
  --public
```

### Option C: Private Repository
```bash
# Create private repository (if preferred)
gh repo create paddle-document-processor \
  --description "Intelligent document processing with Paddle OCR & UIE" \
  --private
```

## 🔗 Step 3: Configure Git Remote

```bash
# Add the remote repository (replace USERNAME with your GitHub username)
git remote add origin https://github.com/USERNAME/paddle-document-processor.git

# Or if you created a different name:
git remote add origin https://github.com/USERNAME/paddle-doc-extractor.git
```

## 📤 Step 4: Push to GitHub

### Push Everything (Recommended for first push)
```bash
# Push all branches and tags
git push -u origin --all
git push -u origin --tags
```

### Push Main Branch Only
```bash
# Push only the main branch
git push -u origin main
```

## 🔍 Step 5: Verify Repository

```bash
# View your new repository
gh repo view paddle-document-processor

# Open repository in browser
gh repo view paddle-document-processor --web
```

## ⚙️ Step 6: Configure Repository Settings

```bash
# Enable repository features
gh repo edit paddle-document-processor \
  --enable-wiki \
  --enable-issues \
  --enable-projects

# Add topics for discoverability
gh repo edit paddle-document-processor \
  --add-topic paddle \
  --add-topic document-processing \
  --add-topic ocr \
  --add-topic uie \
  --add-topic pdf-extraction \
  --add-topic flask \
  --add-topic python \
  --add-topic machine-learning
```

## 🛡️ Step 7: Set Up Branch Protection (Optional but Recommended)

```bash
# Enable branch protection for main branch
gh api repos/USERNAME/paddle-document-processor/branches/main/protection \
  --method PUT \
  --field required_status_checks='{"strict": true, "contexts": ["continuous-integration"]}' \
  --field enforce_admins=false \
  --field required_pull_request_reviews='{"required_approving_review_count": 1}'
```

## 🚀 Quick Setup Script

Here's a complete script you can run:

```bash
#!/bin/bash

# GitHub Repository Setup Script
# Paddle Document Processor

echo "🚀 Setting up GitHub repository for Paddle Document Processor..."

# Configuration
REPO_NAME="paddle-document-processor"
REPO_DESCRIPTION="Intelligent document processing with Paddle OCR & UIE for PDF, DOCX, and image files"
USERNAME="your-github-username"  # Replace with your GitHub username

# Step 1: Create repository
echo "📁 Creating repository..."
gh repo create "$REPO_NAME" \
  --description "$REPO_DESCRIPTION" \
  --public \
  --disable-wiki=false \
  --disable-issues=false

# Step 2: Add remote
echo "🔗 Adding remote..."
git remote add origin "https://github.com/$USERNAME/$REPO_NAME.git"

# Step 3: Push code
echo "📤 Pushing code..."
git push -u origin main

# Step 4: Add topics
echo "🏷️ Adding topics..."
gh repo edit "$REPO_NAME" \
  --add-topic paddle \
  --add-topic document-processing \
  --add-topic ocr \
  --add-topic uie \
  --add-topic flask \
  --add-topic python

# Step 5: Verify
echo "✅ Repository setup complete!"
echo "🔗 Repository URL: https://github.com/$USERNAME/$REPO_NAME"
echo "🌐 Opening in browser..."
gh repo view "$REPO_NAME" --web

echo "🎉 All done! Your repository is ready."
```

## 📊 Repository Status Commands

```bash
# Check repository status
gh repo view paddle-document-processor

# List your repositories
gh repo list --limit 10

# Get repository statistics
gh api repos/USERNAME/paddle-document-processor --jq '.{stars, forks, watchers, size, created_at, updated_at}'

# Check CI/CD status
gh run list --repo USERNAME/paddle-document-processor
```

## 🔧 Troubleshooting

### If repository creation fails:
```bash
# Check authentication
gh auth status

# Re-authenticate if needed
gh auth login

# Try with different name
gh repo create paddle-document-processor-2 --public
```

### If push fails:
```bash
# Check remote configuration
git remote -v

# Remove and re-add remote
git remote remove origin
git remote add origin https://github.com/USERNAME/paddle-document-processor.git

# Force push (use carefully)
git push -f origin main
```

### If you need to start over:
```bash
# Remove git remote
git remote remove origin

# Delete GitHub repository (careful!)
gh repo delete USERNAME/paddle-document-processor --confirm

# Then recreate following steps above
```

## 🎯 One-Command Setup

For the fastest setup, run this single command (replace USERNAME):

```bash
# Complete setup in one command
REPO="paddle-document-processor" && \
USER="your-github-username" && \
gh repo create "$REPO" --description "Intelligent document processing with Paddle OCR & UIE" --public && \
git remote add origin "https://github.com/$USER/$REPO.git" && \
git push -u origin main && \
gh repo view "$REPO" --web
```

## 📋 Post-Setup Checklist

After running the commands above:

- [ ] Repository created successfully
- [ ] Code pushed to GitHub
- [ ] Repository accessible in browser
- [ ] Topics added for discoverability
- [ ] Repository settings configured
- [ ] README.md displays correctly
- [ ] CI/CD pipeline triggered (check Actions tab)

## 🚀 You're Ready!

Your Paddle document processing repository is now live on GitHub with:
- ✅ Professional documentation
- ✅ Comprehensive CI/CD pipeline
- ✅ Community-friendly setup
- ✅ Security best practices
- ✅ Ready for collaboration

Start sharing your amazing document processing system with the world! 🎉