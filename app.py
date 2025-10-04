import os
import csv
import io
from flask import Flask, render_template, request, redirect, url_for, flash, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func, extract
from datetime import datetime, date, timedelta
from werkzeug.utils import secure_filename
from collections import defaultdict

try:
    import locale
    locale.setlocale(locale.LC_TIME, 'fr_FR.UTF-8')
except locale.Error:
    try:
        locale.setlocale(locale.LC_TIME, 'French_France.1252')
    except locale.Error:
        print("Locale 'fr_FR' non supportée, les noms de mois seront en anglais.")


basedir = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = 'une-cle-secrete-qui-sera-changee-plus-tard' 
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'gestioloc.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join(basedir, 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'pdf', 'gif', 'csv'}

db = SQLAlchemy(app)


class Projet(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nom = db.Column(db.String(100), nullable=False)
    budget_initial = db.Column(db.Float, nullable=False)
    depenses = db.relationship('Depense', backref='projet', lazy=True, cascade="all, delete-orphan")
    liste_achats = db.relationship('ListeAchat', backref='projet', lazy=True, cascade="all, delete-orphan")
    taches = db.relationship('TacheSuivi', backref='projet', lazy=True, cascade="all, delete-orphan")
    revenus = db.relationship('Revenu', backref='projet', lazy=True, cascade="all, delete-orphan")
    charges = db.relationship('Charge', backref='projet', lazy=True, cascade="all, delete-orphan")

class Depense(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    description = db.Column(db.String(200), nullable=False)
    montant = db.Column(db.Float, nullable=False)
    categorie = db.Column(db.String(50), nullable=False, default="Autre")
    date_depense = db.Column(db.Date, nullable=False)
    projet_id = db.Column(db.Integer, db.ForeignKey('projet.id'), nullable=False)
    justificatif_filename = db.Column(db.String(100), nullable=True)

class ListeAchat(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    description = db.Column(db.String(200), nullable=False)
    montant_estime = db.Column(db.Float, nullable=False)
    est_achete = db.Column(db.Boolean, default=False, nullable=False)
    projet_id = db.Column(db.Integer, db.ForeignKey('projet.id'), nullable=False)

class TacheSuivi(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    description = db.Column(db.String(300), nullable=False)
    status = db.Column(db.String(20), default='à faire', nullable=False)
    date_creation = db.Column(db.Date, default=datetime.utcnow)
    projet_id = db.Column(db.Integer, db.ForeignKey('projet.id'), nullable=False)

class Revenu(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    description = db.Column(db.String(200), nullable=False)
    montant = db.Column(db.Float, nullable=False)
    source = db.Column(db.String(50), nullable=False, default="Direct")
    date_recette = db.Column(db.Date, nullable=True)
    date_debut = db.Column(db.Date, nullable=True)
    date_fin = db.Column(db.Date, nullable=True)
    projet_id = db.Column(db.Integer, db.ForeignKey('projet.id'), nullable=False)

class Charge(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    description = db.Column(db.String(200), nullable=False)
    montant = db.Column(db.Float, nullable=False)
    date_charge = db.Column(db.Date, nullable=False)
    type_charge = db.Column(db.String(50), nullable=False, default="Ponctuelle")
    frequence = db.Column(db.String(50), nullable=True)
    date_fin = db.Column(db.Date, nullable=True)
    projet_id = db.Column(db.Integer, db.ForeignKey('projet.id'), nullable=False)


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_charges_for_month(year, month, projet_id):
    first_day_of_month = date(year, month, 1)
    next_month = first_day_of_month.replace(day=28) + timedelta(days=4)
    last_day_of_month = next_month - timedelta(days=next_month.day)
    charges_du_mois = Charge.query.filter(Charge.projet_id == projet_id, Charge.type_charge == 'Ponctuelle', extract('year', Charge.date_charge) == year, extract('month', Charge.date_charge) == month).all()
    descriptions_deja_ajoutees = {c.description for c in charges_du_mois if c.type_charge == 'Fixe'}
    charges_fixes = Charge.query.filter(Charge.projet_id == projet_id, Charge.type_charge == 'Fixe', Charge.date_charge <= last_day_of_month, (Charge.date_fin.is_(None) | (Charge.date_fin >= first_day_of_month))).all()
    for charge in charges_fixes:
        if charge.description in descriptions_deja_ajoutees: continue
        applique = False
        if charge.frequence == 'Mensuelle': applique = True
        elif charge.frequence == 'Trimestrielle':
            month_diff = (year - charge.date_charge.year) * 12 + (month - charge.date_charge.month)
            if month_diff >= 0 and month_diff % 3 == 0: applique = True
        elif charge.frequence == 'Annuelle':
            if month == charge.date_charge.month and year >= charge.date_charge.year: applique = True
        if applique:
            day_of_charge = min(charge.date_charge.day, last_day_of_month.day)
            charge_virtuelle = Charge(id=charge.id, description=charge.description, montant=charge.montant, date_charge=date(year, month, day_of_charge), type_charge=charge.type_charge, frequence=charge.frequence, date_fin=charge.date_fin)
            charges_du_mois.append(charge_virtuelle)
            descriptions_deja_ajoutees.add(charge.description)
    return sorted(charges_du_mois, key=lambda c: c.date_charge)

@app.route('/')
def dashboard():
    projet = Projet.query.first()
    if not projet:
        return "<h3>Aucun projet trouvé. Veuillez initialiser la base de données.</h3>"

    today = date.today()
    current_year = today.year
    current_month = today.month
    
    selected_year = request.args.get('year', type=int, default=current_year)
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')

    if start_date_str and end_date_str:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
    else:
        start_date = date(selected_year, 1, 1)
        end_date = date(selected_year, 12, 31)
    
    date_ref_revenu = Revenu.date_debut

    # Calculs pour la performance du mois en cours
    month_names = {i: datetime(2000, i, 1).strftime('%B').capitalize() for i in range(1, 13)}
    revenus_mois_en_cours = Revenu.query.filter(Revenu.projet_id == projet.id, extract('year', date_ref_revenu) == current_year, extract('month', date_ref_revenu) == current_month).all()
    charges_mois_en_cours_obj = get_charges_for_month(current_year, current_month, projet.id)
    total_revenus_mois_en_cours = sum(r.montant for r in revenus_mois_en_cours)
    total_charges_mois_en_cours = sum(c.montant for c in charges_mois_en_cours_obj)
    cash_flow_mois_en_cours = total_revenus_mois_en_cours - total_charges_mois_en_cours

    cout_total_travaux = db.session.query(func.sum(Depense.montant)).filter_by(projet_id=projet.id).scalar() or 0
    total_revenus_global = db.session.query(func.sum(Revenu.montant)).filter_by(projet_id=projet.id).scalar() or 0
    total_charges_global = db.session.query(func.sum(Charge.montant)).filter_by(projet_id=projet.id).scalar() or 0
    bilan_global = total_revenus_global - total_charges_global - cout_total_travaux

    revenus_periode = Revenu.query.filter(Revenu.projet_id == projet.id, date_ref_revenu.isnot(None), Revenu.date_fin.isnot(None), date_ref_revenu.between(start_date, end_date)).all()
    
    total_nuits_louees = sum((r.date_fin - r.date_debut).days for r in revenus_periode)
    total_revenus_periode = sum(r.montant for r in revenus_periode)
    jours_dans_periode = (end_date - start_date).days + 1
    
    taux_remplissage = (total_nuits_louees / jours_dans_periode) * 100 if jours_dans_periode > 0 else 0
    adr = total_revenus_periode / total_nuits_louees if total_nuits_louees > 0 else 0
    revpar = total_revenus_periode / jours_dans_periode if jours_dans_periode > 0 else 0
    
    annee_graphique = start_date.year
    cash_flow_annuel_data = []
    for month in range(1, 13):
        revenus_du_mois = db.session.query(func.sum(Revenu.montant)).filter_by(projet_id=projet.id).filter(extract('year', date_ref_revenu) == annee_graphique, extract('month', date_ref_revenu) == month).scalar() or 0
        charges_du_mois_obj = get_charges_for_month(annee_graphique, month, projet.id)
        total_charges_du_mois = sum(c.montant for c in charges_du_mois_obj)
        cash_flow_annuel_data.append(revenus_du_mois - total_charges_du_mois)
    
    return render_template(
        'dashboard.html',
        projet=projet,
        cout_total_travaux=cout_total_travaux,
        total_revenus=total_revenus_global,
        total_charges=total_charges_global,
        bilan_global=bilan_global,
        cash_flow_annuel_data=cash_flow_annuel_data,
        annee_graphique=annee_graphique,
        taux_remplissage=taux_remplissage,
        total_nuits_louees=total_nuits_louees,
        adr=adr,
        revpar=revpar,
        start_date=start_date,
        end_date=end_date,
        total_revenus_mois_en_cours=total_revenus_mois_en_cours,
        total_charges_mois_en_cours=total_charges_mois_en_cours,
        cash_flow_mois_en_cours=cash_flow_mois_en_cours,
        month_names=month_names,
        current_month=current_month
    )

@app.route('/travaux')
def travaux():
    projet = Projet.query.first()
    if not projet: return "<h3>Aucun projet trouvé. Veuillez initialiser la base de données.</h3>"
    depenses = Depense.query.filter_by(projet_id=projet.id).order_by(Depense.date_depense.desc()).all()
    liste_achats = ListeAchat.query.filter_by(projet_id=projet.id, est_achete=False).all()
    taches_a_faire = TacheSuivi.query.filter_by(projet_id=projet.id, status='à faire').order_by(TacheSuivi.date_creation).all()
    cout_total_realise = sum(d.montant for d in depenses)
    cout_total_previsionnel = sum(item.montant_estime for item in liste_achats)
    engagement_total = cout_total_realise + cout_total_previsionnel
    reste_a_depenser = projet.budget_initial - engagement_total
    return render_template('travaux.html', projet=projet, depenses=depenses, liste_achats=liste_achats, taches_a_faire=taches_a_faire, cout_total_realise=cout_total_realise, cout_total_previsionnel=cout_total_previsionnel, reste_a_depenser=reste_a_depenser, engagement_total=engagement_total)

@app.route('/location')
def location():
    projet = Projet.query.first()
    current_year = datetime.now().year
    current_month = datetime.now().month
    selected_year = request.args.get('year', type=int, default=current_year)
    selected_month = request.args.get('month', type=int, default=current_month)
    date_ref_revenu = Revenu.date_recette if Revenu.date_debut is None else Revenu.date_debut
    revenus_filtres = Revenu.query.filter_by(projet_id=projet.id).filter(extract('year', date_ref_revenu) == selected_year, extract('month', date_ref_revenu) == selected_month).order_by(date_ref_revenu.desc()).all()
    charges_filtrees = get_charges_for_month(selected_year, selected_month, projet.id)
    total_revenus_mois = sum(r.montant for r in revenus_filtres)
    total_charges_mois = sum(c.montant for c in charges_filtrees)
    cash_flow_mois = total_revenus_mois - total_charges_mois
    cash_flow_annuel_data = []
    for month in range(1, 13):
        revenus_du_mois = db.session.query(func.sum(Revenu.montant)).filter_by(projet_id=projet.id).filter(extract('year', date_ref_revenu) == selected_year, extract('month', date_ref_revenu) == month).scalar() or 0
        charges_du_mois_obj = get_charges_for_month(selected_year, month, projet.id)
        total_charges_du_mois = sum(c.montant for c in charges_du_mois_obj)
        cash_flow_annuel_data.append(revenus_du_mois - total_charges_du_mois)
    rev_years = db.session.query(extract('year', date_ref_revenu)).filter(date_ref_revenu.isnot(None)).distinct().all()
    ch_years = db.session.query(extract('year', Charge.date_charge)).filter(Charge.date_charge.isnot(None)).distinct().all()
    available_years = sorted(list(set([y[0] for y in rev_years + ch_years])), reverse=True)
    if not available_years: available_years.append(current_year)
    month_names = {1: 'Janvier', 2: 'Février', 3: 'Mars', 4: 'Avril', 5: 'Mai', 6: 'Juin', 7: 'Juillet', 8: 'Août', 9: 'Septembre', 10: 'Octobre', 11: 'Novembre', 12: 'Décembre'}
    return render_template('location.html', projet=projet, revenus=revenus_filtres, charges=charges_filtrees, total_revenus_mois=total_revenus_mois, total_charges_mois=total_charges_mois, cash_flow_mois=cash_flow_mois, available_years=available_years, selected_year=selected_year, selected_month=selected_month, month_names=month_names, cash_flow_annuel_data=cash_flow_annuel_data)

@app.route('/charge/add', methods=['POST'])
def add_charge():
    projet = Projet.query.first()
    date_charge = datetime.strptime(request.form.get('date_charge'), '%Y-%m-%d').date()
    type_charge = request.form.get('type_charge')
    frequence = request.form.get('frequence') if type_charge == 'Fixe' else None
    nouvelle_charge = Charge(description=request.form.get('description'), montant=float(request.form.get('montant')), date_charge=date_charge, type_charge=type_charge, frequence=frequence, projet_id=projet.id)
    db.session.add(nouvelle_charge)
    db.session.commit()
    flash(f"Charge '{nouvelle_charge.description}' ajoutée.", 'success')
    return redirect(url_for('location', year=date_charge.year, month=date_charge.month))

@app.route('/charge/delete/<int:charge_id>', methods=['POST'])
def delete_charge(charge_id):
    charge = Charge.query.get_or_404(charge_id)
    year = charge.date_charge.year
    month = charge.date_charge.month
    db.session.delete(charge)
    db.session.commit()
    flash(f"Charge '{charge.description}' supprimée.", 'info')
    return redirect(url_for('location', year=year, month=month))

@app.route('/charge/edit/<int:charge_id>', methods=['GET', 'POST'])
def edit_charge(charge_id):
    charge_a_editer = Charge.query.get_or_404(charge_id)
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'end_recurrence':
            date_fin_str = request.form.get('date_fin_recurrence')
            if date_fin_str:
                charge_a_editer.date_fin = datetime.strptime(date_fin_str, '%Y-%m-%d').date()
                flash(f"La récurrence de la charge '{charge_a_editer.description}' a été terminée.", 'success')
        elif action == 'change_rate':
            date_changement_str = request.form.get('date_changement')
            nouveau_montant_str = request.form.get('nouveau_montant')
            if date_changement_str and nouveau_montant_str:
                date_changement = datetime.strptime(date_changement_str, '%Y-%m-%d').date()
                nouveau_montant = float(nouveau_montant_str)
                charge_a_editer.date_fin = date_changement - timedelta(days=1)
                nouvelle_charge_recurente = Charge(description=charge_a_editer.description, montant=nouveau_montant, date_charge=date_changement, type_charge='Fixe', frequence=charge_a_editer.frequence, projet_id=charge_a_editer.projet_id)
                db.session.add(nouvelle_charge_recurente)
                flash(f"Le tarif de la charge '{charge_a_editer.description}' a été mis à jour.", 'success')
        db.session.commit()
        return redirect(url_for('location', year=charge_a_editer.date_charge.year, month=charge_a_editer.date_charge.month))
    return render_template('edit_charge.html', charge=charge_a_editer)

@app.route('/shopping/add', methods=['POST'])
def add_shopping_item():
    projet = Projet.query.first()
    nouvel_article = ListeAchat(description=request.form.get('description'), montant_estime=float(request.form.get('montant_estime')), projet_id=projet.id)
    db.session.add(nouvel_article)
    db.session.commit()
    flash(f"Article '{nouvel_article.description}' ajouté au budget prévisionnel.", 'success')
    return redirect(url_for('travaux'))

@app.route('/shopping/delete/<int:item_id>', methods=['POST'])
def delete_shopping_item(item_id):
    item = ListeAchat.query.get_or_404(item_id)
    db.session.delete(item)
    db.session.commit()
    flash(f"Article '{item.description}' supprimé du prévisionnel.", 'info')
    return redirect(url_for('travaux'))

@app.route('/expense/add', methods=['POST'])
def add_expense():
    projet = Projet.query.first()
    filename = None
    if 'justificatif' in request.files:
        justificatif_file = request.files['justificatif']
        if justificatif_file.filename != '' and allowed_file(justificatif_file.filename):
            filename = secure_filename(justificatif_file.filename)
            justificatif_file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
    nouvelle_depense = Depense(description=request.form.get('description'), montant=float(request.form.get('montant')), categorie=request.form.get('categorie'), date_depense=datetime.strptime(request.form.get('date'), '%Y-%m-%d').date(), projet_id=projet.id, justificatif_filename=filename)
    db.session.add(nouvelle_depense)
    shopping_item_id = request.form.get('shopping_item_id')
    if shopping_item_id:
        item = ListeAchat.query.get(shopping_item_id)
        if item:
            item.est_achete = True
    db.session.commit()
    flash(f"Dépense '{nouvelle_depense.description}' enregistrée.", 'success')
    return redirect(url_for('travaux'))

@app.route('/expense/delete/<int:expense_id>', methods=['POST'])
def delete_expense(expense_id):
    depense = Depense.query.get_or_404(expense_id)
    db.session.delete(depense)
    db.session.commit()
    flash(f"Dépense '{depense.description}' supprimée.", 'info')
    return redirect(url_for('travaux'))

@app.route('/task/add', methods=['POST'])
def add_task():
    projet = Projet.query.first()
    nouvelle_tache = TacheSuivi(description=request.form.get('description'), projet_id=projet.id)
    db.session.add(nouvelle_tache)
    db.session.commit()
    flash('Tâche ajoutée au suivi.', 'success')
    return redirect(url_for('travaux'))

@app.route('/task/update_status/<int:task_id>', methods=['POST'])
def update_task_status(task_id):
    tache = TacheSuivi.query.get_or_404(task_id)
    nouveau_status = request.form.get('status')
    if nouveau_status in ['validé', 'annulé']:
        tache.status = nouveau_status
        db.session.commit()
        flash(f"Tâche marquée comme '{nouveau_status}'.", 'info')
    return redirect(url_for('travaux'))

@app.route('/project/update_budget', methods=['POST'])
def update_budget():
    projet = Projet.query.first()
    if projet:
        nouveau_budget = request.form.get('new_budget')
        if nouveau_budget:
            projet.budget_initial = float(nouveau_budget)
            db.session.commit()
            flash('Le budget initial a été mis à jour.', 'success')
    return redirect(url_for('travaux'))

@app.route('/convert/form/<int:item_id>')
def convert_form(item_id):
    item = ListeAchat.query.get_or_404(item_id)
    depense_potentielle = {'id': item.id, 'description': item.description, 'montant': item.montant_estime, 'date_depense': datetime.utcnow().date(), 'categorie': 'Autre'}
    return render_template('form_page.html', title="Convertir en Dépense Réelle", action_url=url_for('add_expense'), item=depense_potentielle, item_type='convert', submit_text='Enregistrer la Dépense')

@app.route('/shopping/edit/<int:item_id>', methods=['GET', 'POST'])
def edit_shopping_item(item_id):
    item = ListeAchat.query.get_or_404(item_id)
    if request.method == 'POST':
        item.description = request.form.get('description')
        item.montant_estime = float(request.form.get('montant'))
        db.session.commit()
        flash("Article du prévisionnel mis à jour.", 'success')
        return redirect(url_for('travaux'))
    return render_template('form_page.html', title="Éditer l'article", action_url=url_for('edit_shopping_item', item_id=item.id), item=item, item_type='shopping', submit_text='Mettre à jour')

@app.route('/expense/edit/<int:expense_id>', methods=['GET', 'POST'])
def edit_expense(expense_id):
    depense = Depense.query.get_or_404(expense_id)
    if request.method == 'POST':
        depense.description = request.form.get('description')
        depense.montant = float(request.form.get('montant'))
        depense.date_depense = datetime.strptime(request.form.get('date'), '%Y-%m-%d').date()
        depense.categorie = request.form.get('categorie')
        if 'justificatif' in request.files:
            justificatif_file = request.files['justificatif']
            if justificatif_file.filename != '' and allowed_file(justificatif_file.filename):
                filename = secure_filename(justificatif_file.filename)
                justificatif_file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                depense.justificatif_filename = filename
        db.session.commit()
        flash('Dépense mise à jour.', 'success')
        return redirect(url_for('travaux'))
    return render_template('form_page.html', title='Éditer la Dépense', action_url=url_for('edit_expense', expense_id=depense.id), item=depense, item_type='expense', submit_text='Mettre à jour')

@app.route('/revenue/add', methods=['POST'])
def add_revenue():
    projet = Projet.query.first()
    date_recette_str = request.form.get('date_recette')
    date_debut_str = request.form.get('date_debut')
    date_fin_str = request.form.get('date_fin')
    montant=float(request.form.get('montant'))
    description=request.form.get('description')
    date_recette = datetime.strptime(date_recette_str, '%Y-%m-%d').date() if date_recette_str else None
    date_debut = datetime.strptime(date_debut_str, '%Y-%m-%d').date() if date_debut_str else None
    date_fin = datetime.strptime(date_fin_str, '%Y-%m-%d').date() if date_fin_str else None
    existe_deja = Revenu.query.filter_by(montant=montant, date_debut=date_debut).first()
    if existe_deja:
        flash(f"Un revenu similaire (même montant et date de début) existe déjà. Ajout annulé.", 'warning')
        return redirect(url_for('location'))
    nouveau_revenu = Revenu(description=description, montant=montant, date_recette=date_recette, source=request.form.get('source'), date_debut=date_debut, date_fin=date_fin, projet_id=projet.id)
    db.session.add(nouveau_revenu)
    db.session.commit()
    flash(f"Revenu '{nouveau_revenu.description}' ajouté.", 'success')
    return redirect(url_for('location'))

@app.route('/revenue/delete/<int:revenue_id>', methods=['POST'])
def delete_revenue(revenue_id):
    revenu = Revenu.query.get_or_404(revenue_id)
    db.session.delete(revenu)
    db.session.commit()
    flash(f"Revenu '{revenu.description}' supprimé.", 'info')
    return redirect(url_for('location'))

@app.route('/revenue/import', methods=['POST'])
def import_revenues():
    projet = Projet.query.first()
    if 'csv_file' not in request.files:
        flash('Aucun fichier sélectionné', 'warning')
        return redirect(url_for('location'))
    file = request.files['csv_file']
    if file.filename == '' or not file.filename.endswith('.csv'):
        flash('Fichier invalide ou non sélectionné. Veuillez choisir un fichier .csv', 'warning')
        return redirect(url_for('location'))
    try:
        stream = io.StringIO(file.stream.read().decode("utf-8-sig"), newline=None)
        csv_reader = csv.reader(stream)
        header = next(csv_reader)
        col_map = {'date_paiement': 'Date', 'date_debut': 'Date de début', 'date_fin': 'Date de fin', 'nuits': 'Nuits', 'montant': 'Montant', 'voyageur': 'Voyageur', 'type': 'Type'}
        try:
            col_indices = {key: header.index(val) for key, val in col_map.items()}
        except ValueError as e:
            flash(f"Format CSV non reconnu. Colonne manquante: {e}. Colonnes trouvées: {header}", "warning")
            return redirect(url_for('location'))
        transactions_ajoutees = 0
        doublons_ignores = 0
        for row in csv_reader:
            if row[col_indices['type']] == 'Réservation':
                date_debut = datetime.strptime(row[col_indices['date_debut']], '%m/%d/%Y').date()
                date_fin = datetime.strptime(row[col_indices['date_fin']], '%m/%d/%Y').date()
                date_recette = datetime.strptime(row[col_indices['date_paiement']], '%m/%d/%Y').date()
                montant_str = row[col_indices['montant']].replace('€', '').replace(',', '.').strip()
                montant = float(montant_str)
                nuits = row[col_indices['nuits']]
                voyageur = row[col_indices['voyageur']]
                description = f"Séjour {voyageur} ({nuits} nuits)"
                existe_deja = Revenu.query.filter_by(date_debut=date_debut, montant=montant).first()
                if not existe_deja:
                    nouveau_revenu = Revenu(description=description, montant=montant, date_recette=date_recette, date_debut=date_debut, date_fin=date_fin, source='Airbnb (Import)', projet_id=projet.id)
                    db.session.add(nouveau_revenu)
                    transactions_ajoutees += 1
                else:
                    doublons_ignores += 1
        db.session.commit()
        if transactions_ajoutees > 0 or doublons_ignores > 0:
            flash(f"{transactions_ajoutees} nouveaux revenus importés. {doublons_ignores} doublons ignorés.", 'success')
        else:
            flash("Aucune nouvelle transaction de type 'Réservation' trouvée dans le fichier.", 'info')
    except Exception as e:
        flash(f"Une erreur imprévue est survenue : {e}", "warning")
        return redirect(url_for('location'))
    return redirect(url_for('location'))

@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.route('/project/reset', methods=['POST'])
def reset_project():
    projet = Projet.query.first()
    if projet:
        projet.depenses.clear()
        projet.liste_achats.clear()
        projet.taches.clear()
        db.session.commit()
        flash('Projet réinitialisé !', 'warning')
    return redirect(url_for('travaux'))

def setup_database(app):
    with app.app_context():
        db.create_all()
        if Projet.query.first() is None:
            projet_demo = Projet(nom="Appartement Docteur Fabre Juan les pins", budget_initial=15000.00)
            db.session.add(projet_demo)
            db.session.commit()
            print("Base de données créée et projet de démo ajouté.")

setup_database(app)