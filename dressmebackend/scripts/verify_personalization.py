"""Read-only verification of DressMe/PostgreSQL integration.
Usage: python -m scripts.verify_personalization from dressmebackend.
"""
from app.db.database import get_connection
from app.modules.personalization.services.user_modeling.quiz_definition import check_definition, load_quiz_definition


def main():
    definition=load_quiz_definition()
    issues=check_definition(definition)
    if issues:
        raise SystemExit('Quiz contract errors: '+str(issues))
    with get_connection() as conn:
        objects=['users','wardrobe_items','item_embeddings','outfits','outfit_items','outfit_wear_events',
                 'user_style_quizzes','user_style_quiz_revisions','user_monthly_budgets',
                 'user_purchases','style_reference_vectors']
        for table in objects:
            found=conn.execute('SELECT to_regclass(%s)',(f'public.{table}',)).fetchone()[0]
            print(('OK' if found else 'MISSING'),table)
            if not found: raise SystemExit('Schema missing: '+table)
        counts=conn.execute('''SELECT (SELECT count(*) FROM users),
                              (SELECT count(*) FROM wardrobe_items),
                              (SELECT count(*) FROM outfits),
                              (SELECT count(*) FROM outfit_wear_events),
                              (SELECT count(*) FROM user_style_quizzes),
                              (SELECT count(*) FROM user_purchases)''').fetchone()
        print('Users / closet items / saved outfits / wear events / quizzes / purchases:',counts)
    print('Verified (read-only).')

if __name__=='__main__':main()
