from langchain_community.utilities.sql_database import SQLDatabase
from sqlalchemy import create_engine,text
from langchain_groq import ChatGroq
import os
from dotenv import load_dotenv
from langchain_community.agent_toolkits.sql.toolkit import SQLDatabaseToolkit
from langchain import hub
# Ton URI SQL Server
SQLSERVER_URI = (
    "mssql+pyodbc://@JAWHER/DWH_PSG2"
    "?driver=ODBC+Driver+17+for+SQL+Server"
    "&trusted_connection=yes"
)
load_dotenv() 
groq_api_key = os.getenv("GROQ_API_KEY")

# Initialise Groq comme LLM
llm = ChatGroq(
    api_key=groq_api_key,
    model="llama-3.1-8b-instant",   # ou tout autre modèle dispo via Groq
    temperature=0     # température basse pour du SQL déterministe
)
# Crée le moteur SQLAlchemy
engine = create_engine(SQLSERVER_URI)

# Instancie l'objet LangChain SQLDatabase
db = SQLDatabase(engine)


def get_schema_description():
    # Liste des tables utilisables (méthode recommandée)
    tables = db.get_usable_table_names()  # PAS db.get_table_names()
    schema = {}
    for table in tables:
        col_rows = db.run(
            f"SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = '{table}'"
        )
        schema[table] = col_rows
    return schema

import re

def extract_sql(text):
    """
    Extrait uniquement la requête SQL d'un texte, en nettoyant :
    - Les balises markdown (``` ou ```sql)
    - Les textes d'intro
    - Les lignes vides
    Retourne la requête SQL prête à exécuter.
    """
    # 1. Cherche un bloc ```sql ... ```
    match = re.search(r"```(?:sql)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if match:
        sql = match.group(1).strip()
    else:
        # 2. Cherche la première ligne commençant par SELECT/UPDATE/DELETE/INSERT
        lines = text.splitlines()
        start = -1
        for i, line in enumerate(lines):
            if line.strip().lower().startswith(('select')):
                start = i
                break
        if start >= 0:
            sql = '\n'.join(lines[start:]).strip()
        else:
            sql = text.strip()
    # 3. Supprime les balises ``` au début ou à la fin si elles restent
    sql = re.sub(r"^```(sql)?", "", sql, flags=re.IGNORECASE).strip()
    sql = re.sub(r"```$", "", sql).strip()
    return sql



def execute_query(query):
    with engine.connect() as connection:
        result = connection.execute(text(query))
        columns = result.keys()  # liste des noms de colonnes
        rows = result.fetchall()
        # Transforme chaque row en dictionnaire {col: value}
        data = [dict(zip(columns, row)) for row in rows]
        return columns, data
    


schema_description = get_schema_description()


from langchain_core.prompts import ChatPromptTemplate
from langchain_core.messages import SystemMessage, HumanMessage

prompt = ChatPromptTemplate.from_messages([
    ("system", """
You are a senior SQL Server assistant.

Use ONLY this schema:
{schema}

Rules:
- Return exactly ONE valid SQL Server SELECT statement.
- No prose, no code fences, no comments.
- Use proper JOINs and aliases.
- Do NOT use SELECT *.
- Limit to TOP 5 unless the user asks for a single row (then TOP 1).
"""),
    ("human", "{question}")
])

# 1) Générer SQL (sans agent, sans tools)
def generate_sql(question: str) -> str:
    msg = prompt.format_messages(schema=schema_description, question=question)
    out = llm.invoke(msg)            # llm = ChatGroq(..., temperature=0)
    sql = extract_sql(out.content)   # ta fonction de nettoyage
    return sql

# 2) Exécuter
def get_query_result(user_query: str):
    sql = generate_sql(user_query)
    print(sql)
    columns, data = execute_query(sql)
    return columns, data
