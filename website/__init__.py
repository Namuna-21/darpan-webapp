from flask import Flask, request, jsonify
from flask_jwt_extended import JWTManager
from flask_sqlalchemy import SQLAlchemy
from os import path

db = SQLAlchemy()
DB_NAME = "database.db"

def create_app():
    app = Flask(__name__)
    app.config['JWT_SECRET_KEY'] = 'dfgdjfhsdjdfjghfgdj'
    jwt = JWTManager(app)
    app.config['SQLALCHEMY_DATABASE_URI']=f'sqlite:///{DB_NAME}'
    db.init_app(app)
    
    
    
    from .api import api
    
    app.register_blueprint(api)
    
    from .models import User, Thought
    create_database(app)
    print(app.url_map)

    
    
    return app
def create_database(app):
    if not path.exists(DB_NAME):
        with app.app_context():
            db.create_all()
        
        print('Created Database!')