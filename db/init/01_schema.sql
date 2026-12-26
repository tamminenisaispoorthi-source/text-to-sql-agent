-- E-commerce analytics schema used by the Text-to-SQL agent.
-- Table and column COMMENTs are intentional: the agent introspects them and
-- feeds them to schema retrieval and to the LLM prompt.

CREATE TABLE regions (
    region_id   SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
);
COMMENT ON TABLE regions IS 'US sales regions that customers belong to.';
COMMENT ON COLUMN regions.name IS 'Region name, e.g. Northeast, West.';

CREATE TABLE customers (
    customer_id SERIAL PRIMARY KEY,
    first_name  TEXT NOT NULL,
    last_name   TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    region_id   INT NOT NULL REFERENCES regions(region_id),
    segment     TEXT NOT NULL CHECK (segment IN ('consumer', 'smb', 'enterprise')),
    signup_date DATE NOT NULL
);
COMMENT ON TABLE customers IS 'Customers / buyers / clients who place orders.';
COMMENT ON COLUMN customers.segment IS 'Customer segment: consumer, smb (small business) or enterprise.';
COMMENT ON COLUMN customers.signup_date IS 'Date the customer created their account (joined / registered).';

CREATE TABLE categories (
    category_id SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
);
COMMENT ON TABLE categories IS 'Product categories, e.g. Electronics, Books.';

CREATE TABLE products (
    product_id  SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    category_id INT NOT NULL REFERENCES categories(category_id),
    unit_price  NUMERIC(10, 2) NOT NULL,
    cost        NUMERIC(10, 2) NOT NULL,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE
);
COMMENT ON TABLE products IS 'Product catalog (items / SKUs) with list price and unit cost.';
COMMENT ON COLUMN products.unit_price IS 'Current list price per unit in USD.';
COMMENT ON COLUMN products.cost IS 'Unit cost in USD; margin = unit_price - cost.';
COMMENT ON COLUMN products.is_active IS 'FALSE if the product is discontinued.';

CREATE TABLE orders (
    order_id    SERIAL PRIMARY KEY,
    customer_id INT NOT NULL REFERENCES customers(customer_id),
    order_date  DATE NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('completed', 'shipped', 'pending', 'cancelled', 'returned')),
    channel     TEXT NOT NULL CHECK (channel IN ('web', 'mobile', 'store'))
);
COMMENT ON TABLE orders IS 'Customer orders / purchases. Revenue questions usually count only completed and shipped orders.';
COMMENT ON COLUMN orders.status IS 'Order status: completed, shipped, pending, cancelled or returned.';
COMMENT ON COLUMN orders.channel IS 'Sales channel the order was placed through: web, mobile or store.';

CREATE TABLE order_items (
    order_item_id SERIAL PRIMARY KEY,
    order_id      INT NOT NULL REFERENCES orders(order_id),
    product_id    INT NOT NULL REFERENCES products(product_id),
    quantity      INT NOT NULL CHECK (quantity > 0),
    unit_price    NUMERIC(10, 2) NOT NULL,
    discount      NUMERIC(4, 2) NOT NULL DEFAULT 0
);
COMMENT ON TABLE order_items IS 'Line items of each order. Line revenue / sales = quantity * unit_price * (1 - discount).';
COMMENT ON COLUMN order_items.unit_price IS 'Price per unit at the time of purchase in USD.';
COMMENT ON COLUMN order_items.discount IS 'Fractional discount applied to the line, e.g. 0.10 = 10% off.';

CREATE TABLE payments (
    payment_id  SERIAL PRIMARY KEY,
    order_id    INT NOT NULL REFERENCES orders(order_id),
    amount      NUMERIC(12, 2) NOT NULL,
    method      TEXT NOT NULL CHECK (method IN ('card', 'paypal', 'gift_card')),
    paid_at     DATE NOT NULL
);
COMMENT ON TABLE payments IS 'Payments collected for orders (one per paid order).';
COMMENT ON COLUMN payments.method IS 'Payment method: card, paypal or gift_card.';

CREATE TABLE support_tickets (
    ticket_id   SERIAL PRIMARY KEY,
    customer_id INT NOT NULL REFERENCES customers(customer_id),
    created_at  TIMESTAMP NOT NULL,
    category    TEXT NOT NULL CHECK (category IN ('shipping', 'refund', 'product_defect', 'account', 'billing')),
    priority    TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high', 'urgent')),
    status      TEXT NOT NULL CHECK (status IN ('open', 'resolved', 'closed')),
    resolved_at TIMESTAMP
);
COMMENT ON TABLE support_tickets IS 'Customer support tickets / complaints / cases.';
COMMENT ON COLUMN support_tickets.category IS 'Ticket topic: shipping, refund, product_defect, account or billing.';
COMMENT ON COLUMN support_tickets.resolved_at IS 'When the ticket was resolved; NULL while the ticket is open.';

CREATE INDEX idx_orders_customer ON orders(customer_id);
CREATE INDEX idx_orders_date ON orders(order_date);
CREATE INDEX idx_order_items_order ON order_items(order_id);
CREATE INDEX idx_order_items_product ON order_items(product_id);
CREATE INDEX idx_payments_order ON payments(order_id);
CREATE INDEX idx_tickets_customer ON support_tickets(customer_id);
