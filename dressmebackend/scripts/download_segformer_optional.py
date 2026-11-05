"""One-time warm-up to make Hugging Face checkpoint available in colleagues' cache."""
from app.modules.segmentation.service import _model

def main():
    _,model=_model()
    print('SegFormer ready:',len(model.config.id2label),'labels; CPU; cached weights')

if __name__=='__main__':
    main()
