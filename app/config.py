from pydantic import EmailStr
from pydantic_settings import BaseSettings,SettingsConfigDict

class Settings(BaseSettings):
    database_host:str 
    database_port:int
    database_name:str 
    database_username:str 
    database_password:str 
    secret_key:str 
    algorithm:str
    access_token_expire_minutes:int 
    admin_one : EmailStr
    admin_two: EmailStr
    mail_username: str
    mail_password: str
    mail_from: str
    mail_port: int = 587
    mail_server: str = "smtp.gmail.com"
    model_config = SettingsConfigDict(env_file = ".env")

settings = Settings()