#!/bin/bash
cd frontend
npm install
npm run build
echo "Build complete. Please push the 'dist' folder to your gh-pages branch."
