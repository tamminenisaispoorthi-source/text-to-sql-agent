from app.retriever import LexicalSchemaRetriever, expand_join_paths, load_glossary, tokenize


def names(tables):
    return [t.name for t in tables]


def test_tokenize_drops_stopwords_and_stems_plurals():
    assert tokenize("How many categories have orders?") == ["category", "order"]


def test_retrieves_table_by_name(catalog):
    retriever = LexicalSchemaRetriever(catalog, top_k=2)
    assert names(retriever.retrieve("How many orders were cancelled?"))[0] == "orders"


def test_matches_table_comments_for_synonyms(catalog):
    retriever = LexicalSchemaRetriever(catalog, top_k=2)
    assert "support_tickets" in names(retriever.retrieve("number of complaints"))


def test_matches_categorical_values(catalog):
    retriever = LexicalSchemaRetriever(catalog, top_k=1)
    assert names(retriever.retrieve("how many enterprise accounts"))[0] == "customers"


def test_glossary_maps_business_terms_to_tables(catalog):
    without = LexicalSchemaRetriever(catalog, top_k=4)
    with_glossary = LexicalSchemaRetriever(catalog, top_k=4, glossary=load_glossary())
    assert "order_items" not in names(without.retrieve("top buyers by spend"))
    assert "order_items" in names(with_glossary.retrieve("top buyers by spend"))


def test_join_path_adds_bridge_tables(catalog):
    # order_items -> products -> categories: products is the bridge.
    assert expand_join_paths(catalog, ["order_items", "categories"]) == ["order_items", "categories", "products"]
    # support_tickets -> customers -> regions
    assert "customers" in expand_join_paths(catalog, ["support_tickets", "regions"])


def test_revenue_by_category_includes_everything_needed_to_join(catalog):
    retriever = LexicalSchemaRetriever(catalog, top_k=4, glossary=load_glossary())
    got = set(names(retriever.retrieve("total revenue by product category")))
    assert {"order_items", "products", "categories"} <= got


def test_falls_back_to_full_schema_when_nothing_matches(catalog):
    retriever = LexicalSchemaRetriever(catalog, top_k=2)
    assert len(retriever.retrieve("zzz qqq")) == len(catalog)
