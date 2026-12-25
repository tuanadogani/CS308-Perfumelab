from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient
from catalog.factories import make_product, make_user
from catalog.models import Category, Product
from orders.models import Order, OrderItem, Delivery
from reviews.models import Comment
from cart.models import Cart
from cart.services import add_to_cart
from orders.services import place_order

BASE = '/api/product-manager/'


class ProductCostAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.manager = make_user('product_manager')
        self.product = make_product(price='1000.00', cost=Decimal('600.00'))
        self.url = BASE + f'products/{self.product.pk}/'
        self.client.force_authenticate(self.manager)
        self.payload = dict(name='Cost test', model='C1', serial_number='COST-NEW', description='Fresh',
                            brand='Test brand', category=self.product.category.slug, volume_ml=50,
                            stock=4, warranty_status='2 years', distributor='Distributor')

    def test_cost_can_be_set_on_create_and_used_in_profit_without_rewriting_old_orders(self):
        response = self.client.post(BASE + 'products/', {**self.payload, 'cost': '350.25'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        created = Product.objects.get(pk=response.data['id'])
        self.assertEqual(created.cost, Decimal('350.25'))
        self.assertEqual(response.data['cost'], '350.25')
        self.assertEqual(created.price, 0)  # sales manager still owns pricing

        customer = make_user()
        cart = Cart.objects.create(user=customer)
        add_to_cart(cart, self.product, 2)
        order = place_order(customer, cart)
        self.assertEqual(order.items.get().unit_cost, Decimal('600.00'))
        response = self.client.patch(self.url, {'cost': '700.00'}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['cost'], '700.00')
        self.assertEqual(order.items.get().unit_cost, Decimal('600.00'))
        self.client.force_authenticate(make_user('sales_manager'))
        report = self.client.get('/api/sales/revenue/').data
        self.assertEqual(report['totalCost'], 1200.0)
        self.assertEqual(report['profit'], 800.0)
        self.product.refresh_from_db()
        add_to_cart(cart, self.product)
        self.assertEqual(place_order(customer, cart).items.get().unit_cost, Decimal('700.00'))

    def test_optional_cost_preserves_default_omitted_updates_and_explicit_zero(self):
        for i, extra in enumerate(({}, {'cost': None}, {'cost': '0.00'})):
            response = self.client.post(BASE + 'products/', {
                **self.payload, 'serial_number': f'COST-DEFAULT-{i}', **extra,
            }, format='json')
            self.assertEqual(response.status_code, 201, response.data)
            self.assertEqual(response.data['cost'], '0.00' if i == 2 else None)
        response = self.client.patch(self.url, {'stock': 5}, format='json')
        self.assertEqual(response.data['cost'], '600.00')
        self.assertEqual(self.client.get(self.url).data['cost'], '600.00')
        response = self.client.patch(self.url, {'cost': None}, format='json')
        self.assertIsNone(response.data['cost'])
        self.product.refresh_from_db()
        self.assertEqual(self.product.effective_cost, Decimal('500.00'))
        self.client.patch(self.url, {'cost': '0.00'}, format='json')
        self.product.refresh_from_db()
        self.assertEqual(self.product.effective_cost, Decimal('0.00'))

    def test_invalid_cost_does_not_change_product_or_create_record(self):
        count = Product.objects.count()
        for bad in ('-0.01', 'abc', '1.001', '100000000.00', 'NaN', 'Infinity'):
            with self.subTest(cost=bad):
                self.assertEqual(self.client.patch(self.url, {'cost': bad}, format='json').status_code, 400)
                self.assertEqual(self.client.post(BASE + 'products/', {**self.payload, 'cost': bad}, format='json').status_code, 400)
        self.product.refresh_from_db()
        self.assertEqual(self.product.cost, Decimal('600.00'))
        self.assertEqual(Product.objects.count(), count)

    def test_cost_is_manager_only_and_not_exposed_to_shoppers(self):
        for role in ('customer', 'sales_manager', 'support_agent', None):
            self.client.force_authenticate(make_user(role) if role else None)
            with self.subTest(role=role):
                response = self.client.patch(self.url, {'cost': '1.00'}, format='json')
                self.assertEqual(response.status_code, 403 if role else 401)
        self.product.refresh_from_db()
        self.assertEqual(self.product.cost, Decimal('600.00'))
        self.client.force_authenticate(None)
        for url in ('/api/products/', f'/api/products/{self.product.pk}/'):
            data = self.client.get(url).data
            rows = data if isinstance(data, list) else [data]
            for row in rows:
                self.assertNotIn('cost', row)
                self.assertNotIn('effectiveCost', row)


class ProductManagerAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.manager = make_user('product_manager')
        self.customer = make_user()
        self.product = make_product()
        self.client.force_authenticate(self.manager)

    def test_every_endpoint_is_role_protected(self):
        endpoints = ['products/', f'products/{self.product.pk}/', 'categories/',
                     f'categories/{self.product.category_id}/', 'deliveries/', 'comments/']
        for role in ['customer', 'sales_manager', 'support_agent']:
            self.client.force_authenticate(make_user(role))
            for endpoint in endpoints:
                self.assertEqual(self.client.get(BASE + endpoint).status_code, 403)
            self.assertEqual(self.client.patch(BASE + 'orders/1/status/', {'status': 'delivered'}, format='json').status_code, 403)
            self.assertEqual(self.client.patch(BASE + 'comments/1/', {'approve': True}, format='json').status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(BASE + 'products/').status_code, 401)

    def test_create_update_stock_and_soft_delete(self):
        payload = dict(name='New scent', model='N1', serial_number='UNIQUE-NEW', description='Fresh',
                       brand='New brand', category=self.product.category.slug, gender='Unisex',
                       volume_ml=50, stock=3, warranty_status='2 years', distributor='Distributor',
                       families=['Fresh'], notes={'top': ['Lemon']})
        response = self.client.post(BASE + 'products/', payload, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        pk = response.data['id']
        product = Product.objects.get(pk=pk)
        self.assertEqual(product.notes.get().name, 'Lemon')
        self.assertEqual(product.families.get().name, 'Fresh')
        url = BASE + f'products/{pk}/'
        self.assertEqual(self.client.patch(url, {'stock': -1}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(url, {'stock': 7, 'price': 999}, format='json').status_code, 200)
        product.refresh_from_db()
        self.assertEqual(product.stock, 7)
        self.assertEqual(product.price, 0)
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(f'/api/products/{pk}/').status_code, 404)
        self.assertTrue(Product.objects.filter(pk=pk, active=False).exists())
        self.assertEqual(self.client.patch(url, {'active': True}, format='json').status_code, 200)

    def test_category_deletion_protects_existing_products(self):
        self.assertEqual(self.client.delete(BASE + f'categories/{self.product.category_id}/').status_code, 400)
        response = self.client.post(BASE + 'categories/', {'name': 'Cologne', 'slug': 'cologne'}, format='json')
        self.assertEqual(response.status_code, 201)
        pk = response.data['id']
        self.assertEqual(self.client.patch(BASE + f'categories/{pk}/', {'name': 'New Cologne'}, format='json').status_code, 200)
        self.assertEqual(self.client.delete(BASE + f'categories/{pk}/').status_code, 204)
        self.assertFalse(Category.objects.filter(pk=pk).exists())

    def test_delivery_transitions_and_completion(self):
        order = Order.objects.create(user=self.customer, shipping_address='Original address', total=100)
        item = OrderItem.objects.create(order=order, product=self.product, quantity=1, unit_price=100, unit_cost=50)
        delivery = Delivery.objects.create(order_item=item, delivery_address='Original address')
        response = self.client.get(BASE + 'deliveries/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]['customerId'], self.customer.pk)
        self.assertEqual(response.data[0]['address'], 'Original address')
        url = BASE + f'orders/{order.pk}/status/'
        self.assertEqual(self.client.patch(url, {'status': 'delivered'}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(url, {'status': 'in_transit'}, format='json').status_code, 200)
        self.assertEqual(self.client.patch(url, {'status': 'in_transit'}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(url, {'status': 'delivered'}, format='json').status_code, 200)
        delivery.refresh_from_db(); order.refresh_from_db()
        self.assertTrue(delivery.completed)
        self.assertIsNotNone(order.delivered_at)
        self.assertEqual(self.client.patch(url, {'status': 'processing'}, format='json').status_code, 400)

    def test_moderation_requires_explicit_decision(self):
        comment = Comment.objects.create(user=self.customer, product=self.product, text='Excellent')
        self.assertEqual(self.client.get(BASE + 'comments/').data[0]['id'], comment.pk)
        url = BASE + f'comments/{comment.pk}/'
        self.assertEqual(self.client.patch(url, {}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(url, {'approve': True}, format='json').status_code, 200)
        comment.refresh_from_db()
        self.assertTrue(comment.approved)
        self.assertEqual(comment.reviewed_by_id, self.manager.pk)
        self.assertIsNotNone(comment.reviewed_at)
        self.assertEqual(self.client.patch(url, {'approve': False}, format='json').status_code, 200)
        comment.refresh_from_db()
        self.assertFalse(comment.approved)
