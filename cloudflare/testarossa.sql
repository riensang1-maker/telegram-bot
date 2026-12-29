INSERT OR IGNORE INTO variants(id,category,name,term,visible) VALUES(8,1,'Testarossa','1 день',1);
INSERT OR IGNORE INTO rates(days,cents) SELECT id,280 FROM variants WHERE id=8 AND category=1 AND name='Testarossa';
