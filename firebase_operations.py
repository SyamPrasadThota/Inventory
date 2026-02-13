import firebase_admin
from firebase_admin import credentials, firestore
from datetime import datetime
from typing import Dict, List, Optional, Any
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

cred = credentials.Certificate('serviceAccountKey.json')
firebase_admin.initialize_app(cred)
db = firestore.client()


def get_price(product_id: str):
    doc = db.collection('Inventory').document(product_id).get()
    if doc.exists:
        return doc.to_dict().get('price')
    return None


@app.get("/api/inventory")
def get_inventory():
    inventory_items = []
    docs = db.collection('Inventory').stream()

    for doc in docs:
        data = doc.to_dict()
        has_stock = False
        if 'sizes' in data:
            for size, size_data in data['sizes'].items():
                if 'colours' in size_data:
                    for colour, quantity in size_data['colours'].items():
                        if quantity > 0:
                            has_stock = True
                            break
                if has_stock:
                    break

        if has_stock:
            inventory_items.append({
                'product_id': data.get('id'),
                'price': data.get('price'),
                'title': data.get('title'),
                'image': data.get('image'),
                'description': data.get('description'),
                'category': data.get('category')
            })

    return inventory_items if inventory_items else None


@app.get("/api/inventory/{product_id}")
def get_product(product_id: str):
    doc = db.collection('Inventory').document(product_id).get()
    if doc.exists:
        return doc.to_dict()
    return None


@app.post("/api/cart/{cart_id}/increase/{product_id}")
def increase_items(cart_id: str, product_id: str):
    cart_ref = db.collection('Carts').document(cart_id)
    cart_doc = cart_ref.get()

    if not cart_doc.exists:
        return None

    cart_data = cart_doc.to_dict()
    items = cart_data.get('items', [])

    item_found = False
    for item in items:
        if item.get('product_id') == product_id:
            product_doc = db.collection('Inventory').document(product_id).get()
            if product_doc.exists:
                product_data = product_doc.to_dict()
                item_size = item.get('size')
                item_colour = item.get('colour')
                
                if 'sizes' in product_data and item_size in product_data['sizes']:
                    size_data = product_data['sizes'][item_size]
                    if 'colours' in size_data and item_colour in size_data['colours']:
                        available_stock = size_data['colours'][item_colour]
                        
                        if item['no_of_items'] >= available_stock:
                            return {'error': 'Stock limit reached', 'max_stock': available_stock}
            
            item['no_of_items'] += 1
            item_found = True
            break

    if not item_found:
        return None

    cart_ref.update({
        'items': items,
        'updated_at': datetime.now()
    })

    total_cost = calculate_price(cart_id)

    cart_ref.update({
        'total_cost': total_cost,
        'updated_at': datetime.now()
    })

    return cart_ref.get().to_dict()


@app.post("/api/cart/{cart_id}/decrease/{product_id}")
def decrease_items(cart_id: str, product_id: str):
    cart_ref = db.collection('Carts').document(cart_id)
    cart_doc = cart_ref.get()

    if not cart_doc.exists:
        return None

    cart_data = cart_doc.to_dict()
    items = cart_data.get('items', [])

    item_found = False
    for item in items:
        if item.get('product_id') == product_id:
            if item['no_of_items'] > 1:
                item['no_of_items'] -= 1
            else:
                items.remove(item)
            item_found = True
            break

    if not item_found:
        return None

    cart_ref.update({
        'items': items,
        'updated_at': datetime.now()
    })

    total_cost = calculate_price(cart_id)
    if total_cost is None:
        total_cost = 0

    cart_ref.update({
        'total_cost': total_cost,
        'updated_at': datetime.now()
    })

    return cart_ref.get().to_dict()


@app.post("/api/cart/{cart_id}/add")
async def add_to_cart(cart_id: str, request: Request):
    body = await request.json()
    product_id = body.get('product_id')
    colour = body.get('colour')
    size = body.get('size')
    
    product = get_product(product_id)
    if not product:
        return None

    cart_ref = db.collection('Carts').document(cart_id)
    cart_doc = cart_ref.get()

    if not cart_doc.exists:
        cart_ref.set({
            'user_id': 'USER001',
            'items': [],
            'total_cost': 0,
            'created_at': datetime.now(),
            'updated_at': datetime.now()
        })
        cart_doc = cart_ref.get()

    cart_data = cart_doc.to_dict()
    items = cart_data.get('items', [])

    item_exists = False
    for item in items:
        if (item.get('product_id') == product_id and
            item.get('colour') == colour and
            item.get('size') == size):
            item['no_of_items'] += 1
            item_exists = True
            break

    if not item_exists:
        new_item = {
            'product_id': product_id,
            'title': product.get('title'),
            'colour': colour,
            'size': size,
            'price': product.get('price'),
            'no_of_items': 1
        }
        items.append(new_item)

    cart_ref.update({
        'items': items,
        'updated_at': datetime.now()
    })

    total_cost = calculate_price(cart_id)

    cart_ref.update({
        'total_cost': total_cost,
        'updated_at': datetime.now()
    })

    return cart_ref.get().to_dict()


@app.post("/api/cart/{cart_id}/checkout")
def check_out(cart_id: str):
    cart_ref = db.collection('Carts').document(cart_id)
    cart_doc = cart_ref.get()

    if not cart_doc.exists:
        return None

    cart_data = cart_doc.to_dict()
    user_id = cart_data.get('user_id')

    if not user_id:
        return None

    orders = db.collection('Orders').where('user_id', '==', user_id).where('status_of_payment', '==', 'Pending').stream()
    for order in orders:
        db.collection('Orders').document(order.id).delete()

    order_id = f"ORD{datetime.now().strftime('%Y%m%d%H%M%S')}"

    order_data = {
        'order_id': order_id,
        'user_id': user_id,
        'items': cart_data.get('items', []),
        'total_cost': cart_data.get('total_cost', 0),
        'status_of_payment': 'Pending',
        'created_at': datetime.now(),
        'updated_at': datetime.now()
    }

    db.collection('Orders').document(order_id).set(order_data)

    cart_ref.delete()

    return order_data


@app.delete("/api/cart/{cart_id}/remove/{product_id}")
def remove_from_cart(cart_id: str, product_id: str):
    cart_ref = db.collection('Carts').document(cart_id)
    cart_doc = cart_ref.get()

    if not cart_doc.exists:
        return None

    cart_data = cart_doc.to_dict()
    items = cart_data.get('items', [])

    original_length = len(items)
    items = [item for item in items if item.get('product_id') != product_id]

    if len(items) == original_length:
        return None

    cart_ref.update({
        'items': items,
        'updated_at': datetime.now()
    })

    total_cost = calculate_price(cart_id)
    if total_cost is None:
        total_cost = 0

    cart_ref.update({
        'total_cost': total_cost,
        'updated_at': datetime.now()
    })

    return cart_ref.get().to_dict()


def calculate_price(cart_id: str):
    cart_ref = db.collection('Carts').document(cart_id)
    cart_doc = cart_ref.get()

    if not cart_doc.exists:
        return None

    cart_data = cart_doc.to_dict()
    items = cart_data.get('items', [])

    total_cost = 0
    for item in items:
        price = get_price(item.get('product_id'))
        if price:
            total_cost += price * item.get('no_of_items', 0)

    return total_cost


@app.put("/api/orders/{order_id}/verify-payment")
def payment_verified(order_id: str):
    order_ref = db.collection('Orders').document(order_id)
    order_doc = order_ref.get()

    if not order_doc.exists:
        return None

    order_data = order_doc.to_dict()
    items = order_data.get('items', [])

    for item in items:
        product_id = item.get('product_id')
        size = item.get('size')
        colour = item.get('colour')
        quantity = item.get('no_of_items', 0)
        
        product_ref = db.collection('Inventory').document(product_id)
        product_doc = product_ref.get()
        
        if product_doc.exists:
            product_data = product_doc.to_dict()
            if 'sizes' in product_data and size in product_data['sizes']:
                if 'colours' in product_data['sizes'][size] and colour in product_data['sizes'][size]['colours']:
                    current_stock = product_data['sizes'][size]['colours'][colour]
                    product_data['sizes'][size]['colours'][colour] = max(0, current_stock - quantity)
                    product_ref.update({'sizes': product_data['sizes']})

    order_ref.update({
        'status_of_payment': 'Paid',
        'updated_at': datetime.now()
    })

    return order_ref.get().to_dict()


@app.get("/api/inventory/search/{text}")
def search(text: str):
    search_text = text.lower()
    results = []
    docs = db.collection('Inventory').stream()

    for doc in docs:
        data = doc.to_dict()
        
        title = data.get('title', '').lower()
        category = data.get('category', '').lower()
        subcategory = data.get('subcategory', '').lower()

        if search_text in title or search_text in category or search_text in subcategory:
            has_stock = False
            if 'sizes' in data:
                for size, size_data in data['sizes'].items():
                    if 'colours' in size_data:
                        for colour, quantity in size_data['colours'].items():
                            if quantity > 0:
                                has_stock = True
                                break
                    if has_stock:
                        break

            if has_stock:
                results.append({
                    'product_id': data.get('id'),
                    'price': data.get('price'),
                    'title': data.get('title'),
                    'image': data.get('image'),
                    'description': data.get('description'),
                    'category': data.get('category')
                })

    return results if results else None


@app.get("/api/cart/{user_id}")
def get_cart(user_id: str):
    carts = db.collection('Carts').where('user_id', '==', user_id).limit(1).stream()

    cart_doc = None
    for cart in carts:
        cart_doc = cart
        break

    if not cart_doc:
        return None

    cart_data = cart_doc.to_dict()
    items = cart_data.get('items', [])

    product_cache = {}
    for item in items:
        product_id = item.get('product_id')
        if product_id and product_id not in product_cache:
            product = get_product(product_id)
            if product:
                product_cache[product_id] = product

    formatted_items = []
    for item in items:
        product_id = item.get('product_id')
        product = product_cache.get(product_id)
        
        formatted_items.append({
            'product_id': product_id,
            'price': item.get('price'),
            'title': item.get('title'),
            'image': product.get('image') if product else None,
            'no_of_items': item.get('no_of_items'),
            'colour': item.get('colour'),
            'size': item.get('size')
        })

    return {
        'cart_id': cart_doc.id,
        'items': formatted_items,
        'total_price': cart_data.get('total_cost', 0)
    }


@app.get("/api/orders/{user_id}")
def get_orders(user_id: str):
    orders = []
    docs = db.collection('Orders').where('user_id', '==', user_id).stream()
    
    for doc in docs:
        order_data = doc.to_dict()
        orders.append(order_data)
    
    return orders if orders else None


@app.delete("/api/orders/cancel/{order_id}")
def cancel_order(order_id: str):
    order_ref = db.collection('Orders').document(order_id)
    order_doc = order_ref.get()

    if not order_doc.exists:
        return None

    order_data = order_doc.to_dict()
    status = order_data.get('status_of_payment')
    total_cost = order_data.get('total_cost', 0)
    items = order_data.get('items', [])

    refund_amount = total_cost if status == 'Paid' else 0

    if status == 'Paid':
        for item in items:
            product_id = item.get('product_id')
            size = item.get('size')
            colour = item.get('colour')
            quantity = item.get('no_of_items', 0)
            
            product_ref = db.collection('Inventory').document(product_id)
            product_doc = product_ref.get()
            
            if product_doc.exists:
                product_data = product_doc.to_dict()
                if 'sizes' in product_data and size in product_data['sizes']:
                    if 'colours' in product_data['sizes'][size] and colour in product_data['sizes'][size]['colours']:
                        current_stock = product_data['sizes'][size]['colours'][colour]
                        product_data['sizes'][size]['colours'][colour] = current_stock + quantity
                        product_ref.update({'sizes': product_data['sizes']})

    order_ref.delete()

    return {
        'order_id': order_id,
        'status': 'Cancelled',
        'refund_amount': refund_amount,
        'message': 'Your money will be returned in 24 hours' if refund_amount > 0 else 'Order cancelled. No charges were made.'
    }


@app.get("/")
def read_root():
    return "Inventory"


@app.get("/api/cart/stream/{user_id}")
async def stream_cart(user_id: str):
    from fastapi.responses import StreamingResponse
    import asyncio
    import json

    async def event_generator():
        last_cart = None
        while True:
            current_cart = get_cart(user_id)
            if current_cart != last_cart:
                last_cart = current_cart
                yield f"data: {json.dumps(current_cart)}\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/api/inventory/stream")
async def stream_inventory():
    from fastapi.responses import StreamingResponse
    import asyncio
    import json

    async def event_generator():
        last_inventory = None
        while True:
            current_inventory = get_inventory()
            if current_inventory != last_inventory:
                last_inventory = current_inventory
                yield f"data: {json.dumps(current_inventory)}\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)