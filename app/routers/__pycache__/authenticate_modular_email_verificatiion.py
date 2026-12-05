from pydantic import HttpUrl
from fastapi import APIRouter,Depends,status,Response,HTTPException
from sqlalchemy.orm import Session
from .. import schemas,models,utils,config,oAuth
from .. database import get_db 
from fastapi.security import OAuth2PasswordRequestForm
from ..config import settings

def use_email_verification(db : Session = Depends(get_db), current_user = Depends(oAuth.get_current_user)):
    if current_user.is_verified:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,detail="User is already verified")
    