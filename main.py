import os
import re
import cv2
import json
import easyocr
import uvicorn
import numpy as np
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Aadhaar Strict Masking API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

reader = easyocr.Reader(['en'], gpu=False)

# -------------------------------
# Enhance Image
# -------------------------------
def enhance_mobile_photo(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8,8))
    enhanced = clahe.apply(gray)

    enhanced = cv2.GaussianBlur(enhanced, (3,3), 0)

    return enhanced

# -------------------------------
# Clean Digits
# -------------------------------
def get_clean_digits(text):
    text = text.upper().replace('O','0').replace('I','1').replace('L','1').replace('B', '8')
    return re.sub(r'[^0-9]', '', text)

# -------------------------------
# Mask Function
# -------------------------------
def apply_mask(img, bbox, ratio):
    p1 = tuple(map(int, bbox[0]))
    p3 = tuple(map(int, bbox[2]))

    width = p3[0] - p1[0]
    mask_width = int(width * ratio)

    cv2.rectangle(img, p1, (p1[0] + mask_width, p3[1]), (0,0,0), -1)
    return img

# -------------------------------
# MAIN API
# -------------------------------
@app.post("/v1/aadhaar/process")
async def process_document(file: UploadFile = File(...)):
    try:
        contents = await file.read()
        img = cv2.imdecode(np.frombuffer(contents, np.uint8), cv2.IMREAD_COLOR)

        if img is None:
            raise HTTPException(status_code=400, detail="Invalid image format")

        h, w = img.shape[:2]
        img = cv2.resize(img, (1200, int(h * (1200 / w))))

        processed_img = enhance_mobile_photo(img)
        
        results = reader.readtext(processed_img, detail=1)

        extracted = {"aadhaar": None, "vid": None}

        for i, (bbox, text, conf) in enumerate(results):

            if conf < 0.5:
                continue

            clean = get_clean_digits(text)
            text_upper = text.upper()

            h_img = img.shape[0]
            y_position = bbox[0][1]

            if y_position < h_img * 0.4:
                continue

            # Aadhaar detection
            if len(clean) == 12 and not clean.startswith(('0','1')):

                if any(word in text_upper for word in ["ADDRESS", "S/O", "D/O", "ROAD", "STREET", "NAGAR"]):
                    continue

                extracted["aadhaar"] = clean
                img = apply_mask(img, bbox, 0.68)
                continue

            # -------------------------------
            # VID detection (YOUR WORKING LOGIC)
            # -------------------------------

            # VID: same box
            if "VID" in text_upper and len(clean) >= 12:
                extracted["vid"] = clean
                img = apply_mask(img, bbox, 0.79)

            # VID: next box
            elif "VID" in text_upper:
                if i + 1 < len(results):
                    next_bbox, next_text, _ = results[i+1]
                    next_clean = get_clean_digits(next_text)

                    if len(next_clean) >= 12:
                        extracted["vid"] = next_clean
                        img = apply_mask(img, next_bbox, 0.79)

            # VID: standalone 16 digit
            elif len(clean) == 16:
                extracted["vid"] = clean
                img = apply_mask(img, bbox, 0.79)

        _, buffer = cv2.imencode('.jpg', img)

        return Response(
            content=buffer.tobytes(),
            media_type="image/jpeg",
            headers={
                "x-data": json.dumps(extracted),
                "Access-Control-Expose-Headers": "x-data"
            }
        )

    except Exception as e:
        print(f"Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=7860)