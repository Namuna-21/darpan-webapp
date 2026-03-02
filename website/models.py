from . import db
from sqlalchemy.sql import func

class Thought(db.Model):
    id = db.Column(db.Integer, primary_key = True)
    content = db.Column(db.String(1000))
    category = db.Column(db.String(50))
    date = db.Column(db.DateTime(timezone = True), default=func.now())
    user_id = db.Column(db.Integer,db.ForeignKey('user.id'))
    sentiment_score = db.Column(db.Float , nullable=True)
    emotion_type = db.Column(db.String(20) , nullable = True)
    
class User(db.Model):
    id = db.Column(db.Integer, primary_key = True)
    email = db.Column(db.String(150), unique=True)
    password = db.Column(db.String(150))
    first_name = db.Column(db.String(150))
    thoughts = db.relationship('Thought')