import requests
import zipfile
import io
from pathlib import Path

# List of image URLs
urls = [
    "",

]

def download_images_to_zip(urls, output_filename="images.zip"):
    """
    Download images from URLs and save them in a ZIP file.
    
    Args:
        urls: List of image URLs
        output_filename: Name of the output ZIP file
    """
    print(f"Starting download of {len(urls)} images...")
    
    with zipfile.ZipFile(output_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for i, url in enumerate(urls, 1):
            try:
                # Extract filename from URL
                filename = url.split('/')[-1].split('?')[0]
                
                # Download image
                print(f"Downloading {i}/{len(urls)}: {filename}...", end=' ')
                response = requests.get(url, timeout=30)
                response.raise_for_status()
                
                # Add to ZIP file
                zipf.writestr(filename, response.content)
                print("✓")
                
            except Exception as e:
                print(f"✗ Error: {e}")
                continue
    
    print(f"\nDone! Images saved to {output_filename}")

if __name__ == "__main__":
    download_images_to_zip(urls, "downloaded_images.zip")