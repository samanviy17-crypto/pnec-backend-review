"""A resident's named appearance palette."""

from app import db


class SavedTheme(db.Model):
    __tablename__ = 'saved_themes'

    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    id = db.Column(db.String(36), primary_key=True)
    name = db.Column(db.String(60), nullable=False)
    colors = db.Column(db.JSON, nullable=False)

    def to_dict(self):
        return {'id': self.id, 'name': self.name, 'colors': self.colors}
