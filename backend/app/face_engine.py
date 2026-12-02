import os, base64, cv2, numpy as np

FACE_DIR=os.path.join(os.path.dirname(os.path.dirname(__file__)),"data","faces")
CASCADE=cv2.data.haarcascades+"haarcascade_frontalface_default.xml"

def _decode(image_data):
    if "," in image_data:
        image_data=image_data.split(",",1)[1]
    raw=base64.b64decode(image_data)
    arr=np.frombuffer(raw,np.uint8)
    return cv2.imdecode(arr,cv2.IMREAD_COLOR)

def _face(gray):
    detector=cv2.CascadeClassifier(CASCADE)
    faces=detector.detectMultiScale(gray,1.2,5,minSize=(80,80))
    if len(faces)==0: return None
    return max(faces,key=lambda r:r[2]*r[3])

def enroll(student_id,image_data):
    img=_decode(image_data)
    if img is None: raise ValueError("Invalid image")
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    box=_face(gray)
    if box is None: raise ValueError("No face detected")
    x,y,w,h=box
    crop=cv2.resize(gray[y:y+h,x:x+w],(200,200))
    os.makedirs(FACE_DIR,exist_ok=True)
    path=os.path.join(FACE_DIR,f"{student_id}.png")
    if not cv2.imwrite(path,crop): raise ValueError("Could not save face")
    return {"path":path,"box":[int(x),int(y),int(w),int(h)]}

def verify(image_data,threshold=70):
    img=_decode(image_data)
    if img is None: raise ValueError("Invalid image")
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    box=_face(gray)
    if box is None: return {"recognized":False,"reason":"no_face"}
    x,y,w,h=box
    probe=cv2.resize(gray[y:y+h,x:x+w],(200,200))
    if not os.path.isdir(FACE_DIR): return {"recognized":False,"reason":"no_enrolled_faces"}
    recognizer=cv2.face.LBPHFaceRecognizer_create()
    paths=[]
    labels=[]
    for name in os.listdir(FACE_DIR):
        if not name.endswith(".png"): continue
        try: label=int(os.path.splitext(name)[0])
        except ValueError: continue
        paths.append(os.path.join(FACE_DIR,name));labels.append(label)
    if not paths:return {"recognized":False,"reason":"no_enrolled_faces"}
    recognizer.train([cv2.imread(p,cv2.IMREAD_GRAYSCALE) for p in paths],np.array(labels,dtype=np.int32))
    label,confidence=recognizer.predict(probe)
    return {
        "recognized": bool(confidence <= threshold),
        "student_id": int(label) if confidence <= threshold else None,
        "confidence": float(confidence),
        "box":[int(x),int(y),int(w),int(h)]
    }


def remove(student_id):
    path=os.path.join(FACE_DIR,f"{student_id}.png")
    if os.path.exists(path):
        os.remove(path)

def image_data(student_id):
    path=os.path.join(FACE_DIR,f"{student_id}.png")
    if not os.path.exists(path):
        return None
    with open(path,"rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()
