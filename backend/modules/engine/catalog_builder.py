"""Prompt-grounded product catalogue.

The intake model decides the business type; this module reads *what the customer actually sells* from the brief
("a bakery selling cakes, cupcakes and cookies") and builds products, categories, prices and descriptions for those
items. It is local and deterministic: the same brief gives the same catalogue, and no model or API call is made.
"""
import re
from hashlib import sha256

# Known product nouns: singular keyword -> (emoji, named variants). Unknown nouns still work (see _variants).
KNOWN = {
    # food & drink
    "cake": ("🎂", ["Chocolate fudge cake", "Red velvet cake", "Lemon drizzle cake", "Vanilla birthday cake"]),
    "cupcake": ("🧁", ["Strawberry cupcake", "Salted caramel cupcake", "Vanilla bean cupcake", "Chocolate cupcake"]),
    "cookie": ("🍪", ["Chocolate chip cookie", "Oatmeal raisin cookie", "Double chocolate cookie", "Sugar cookie"]),
    "brownie": ("🍫", ["Fudge brownie", "Walnut brownie", "Salted caramel brownie"]),
    "bread": ("🍞", ["Sourdough loaf", "Whole wheat bread", "Garlic bread", "Brioche loaf"]),
    "croissant": ("🥐", ["Butter croissant", "Almond croissant", "Chocolate croissant"]),
    "pastry": ("🥐", ["Danish pastry", "Cinnamon roll", "Apple turnover", "Eclair"]),
    "donut": ("🍩", ["Glazed donut", "Chocolate donut", "Sprinkle donut", "Boston cream donut"]),
    "muffin": ("🧁", ["Blueberry muffin", "Chocolate chip muffin", "Banana nut muffin"]),
    "pie": ("🥧", ["Apple pie", "Cherry pie", "Pecan pie"]),
    "cheesecake": ("🍰", ["New York cheesecake", "Blueberry cheesecake", "Lotus cheesecake"]),
    "dessert": ("🍮", ["Tiramisu", "Chocolate mousse", "Creme brulee", "Panna cotta"]),
    "ice cream": ("🍨", ["Vanilla ice cream", "Chocolate ice cream", "Mango ice cream", "Pistachio ice cream"]),
    "pizza": ("🍕", ["Margherita pizza", "Pepperoni pizza", "BBQ chicken pizza", "Veggie supreme pizza"]),
    "burger": ("🍔", ["Classic beef burger", "Crispy chicken burger", "Double cheeseburger", "Veggie burger"]),
    "sandwich": ("🥪", ["Club sandwich", "Grilled cheese sandwich", "Chicken pesto sandwich"]),
    "pasta": ("🍝", ["Spaghetti bolognese", "Fettuccine alfredo", "Penne arrabbiata"]),
    "salad": ("🥗", ["Caesar salad", "Greek salad", "Garden salad"]),
    "sushi": ("🍣", ["Salmon nigiri", "California roll", "Tuna maki", "Dragon roll"]),
    "biryani": ("🍛", ["Chicken biryani", "Beef biryani", "Vegetable biryani"]),
    "karahi": ("🍲", ["Chicken karahi", "Mutton karahi"]),
    "kebab": ("🍢", ["Seekh kebab", "Chicken tikka", "Shami kebab"]),
    "taco": ("🌮", ["Beef taco", "Chicken taco", "Fish taco"]),
    "noodle": ("🍜", ["Chicken chow mein", "Ramen bowl", "Pad thai"]),
    "fries": ("🍟", ["Classic fries", "Loaded fries", "Curly fries"]),
    "coffee": ("☕", ["Cappuccino", "Caffe latte", "Flat white", "Iced americano"]),
    "tea": ("🍵", ["Masala chai", "Green tea", "Earl grey tea", "Iced peach tea"]),
    "juice": ("🧃", ["Fresh orange juice", "Mango smoothie", "Strawberry shake"]),
    "smoothie": ("🥤", ["Berry smoothie", "Mango smoothie", "Green detox smoothie"]),
    "chocolate": ("🍫", ["Dark chocolate bar", "Milk chocolate truffles", "Hazelnut pralines"]),
    "honey": ("🍯", ["Raw wildflower honey", "Sidr honey", "Acacia honey"]),
    "fruit": ("🍎", ["Seasonal fruit box", "Fresh mangoes", "Red apples", "Bananas"]),
    "vegetable": ("🥕", ["Organic vegetable box", "Fresh tomatoes", "Baby spinach"]),
    "grocery": ("🛒", ["Basmati rice", "Cooking oil", "Whole wheat flour", "Lentils"]),
    "meal": ("🍱", ["Chicken rice bowl", "Grilled fish platter", "Vegetable curry"]),
    # flowers & gifts
    "bouquet": ("💐", ["Spring bouquet", "Pastel bouquet", "Wildflower bouquet", "Luxury rose bouquet"]),
    "rose": ("🌹", ["Red rose bouquet", "Pink roses", "White roses", "Rose box"]),
    "tulip": ("🌷", ["Mixed tulips", "Yellow tulips", "Pink tulips"]),
    "orchid": ("🪻", ["White orchid plant", "Purple orchid", "Mini orchid"]),
    "sunflower": ("🌻", ["Sunflower bunch", "Sunflower vase"]),
    "lily": ("🌸", ["White lilies", "Stargazer lilies"]),
    "plant": ("🪴", ["Monstera plant", "Snake plant", "Peace lily", "Succulent set"]),
    "flower": ("💐", ["Seasonal flower bouquet", "Rose bouquet", "Tulip bunch", "Orchid arrangement"]),
    "gift": ("🎁", ["Gift hamper", "Birthday gift box", "Chocolate gift set"]),
    "candle": ("🕯️", ["Vanilla scented candle", "Lavender candle", "Soy wax candle"]),
    # clothing
    "t-shirt": ("👕", ["Graphic t-shirt", "Oversized t-shirt", "Basic cotton t-shirt", "Striped t-shirt"]),
    "shirt": ("👔", ["Oxford shirt", "Linen shirt", "Denim shirt", "Flannel shirt"]),
    "hoodie": ("🧥", ["Zip-up hoodie", "Oversized hoodie", "Fleece hoodie"]),
    "jacket": ("🧥", ["Denim jacket", "Bomber jacket", "Leather jacket", "Puffer jacket"]),
    "dress": ("👗", ["Floral summer dress", "Black evening dress", "Wrap dress", "Maxi dress"]),
    "jeans": ("👖", ["Slim-fit jeans", "Straight-leg jeans", "Wide-leg jeans"]),
    "trouser": ("👖", ["Chino trousers", "Cargo trousers", "Tailored trousers"]),
    "kurta": ("👘", ["Embroidered kurta", "Cotton kurta", "Lawn kurta"]),
    "shalwar kameez": ("👘", ["Lawn shalwar kameez", "Embroidered shalwar kameez"]),
    "abaya": ("🧕", ["Classic black abaya", "Embroidered abaya", "Open-front abaya"]),
    "scarf": ("🧣", ["Silk scarf", "Wool scarf", "Printed scarf"]),
    "sneaker": ("👟", ["White leather sneakers", "Running sneakers", "High-top sneakers", "Retro sneakers"]),
    "shoe": ("👞", ["Leather loafers", "Running shoes", "Chelsea boots", "Canvas shoes"]),
    "heel": ("👠", ["Block heels", "Stiletto heels", "Strappy sandals"]),
    "sock": ("🧦", ["Ankle socks pack", "Wool socks", "Patterned socks"]),
    "kids clothing": ("🧸", ["Kids t-shirt", "Kids dungarees", "Baby romper"]),
    # accessories & jewellery
    "bag": ("👜", ["Leather tote bag", "Crossbody bag", "Canvas backpack", "Clutch bag"]),
    "wallet": ("👛", ["Leather bifold wallet", "Card holder", "Zip wallet"]),
    "watch": ("⌚", ["Classic leather watch", "Steel chronograph watch", "Minimalist watch"]),
    "sunglasses": ("🕶️", ["Aviator sunglasses", "Round sunglasses", "Cat-eye sunglasses"]),
    "belt": ("🪢", ["Leather belt", "Canvas belt", "Reversible belt"]),
    "cap": ("🧢", ["Baseball cap", "Bucket hat", "Snapback cap"]),
    "ring": ("💍", ["Sterling silver band ring", "Twisted silver ring", "Gemstone ring", "Stackable ring set"]),
    "necklace": ("📿", ["Silver pendant necklace", "Layered chain necklace", "Pearl necklace", "Name necklace"]),
    "earring": ("✨", ["Silver hoop earrings", "Pearl stud earrings", "Drop earrings"]),
    "bracelet": ("✨", ["Silver chain bracelet", "Charm bracelet", "Beaded bracelet", "Bangle"]),
    "pendant": ("✨", ["Heart pendant", "Initial pendant", "Crystal pendant"]),
    "jewellery": ("💍", ["Silver ring", "Pendant necklace", "Hoop earrings", "Charm bracelet"]),
    # electronics
    "phone": ("📱", ["Smartphone 128GB", "Smartphone 256GB Pro", "Budget smartphone"]),
    "laptop": ("💻", ["14-inch ultrabook", "Gaming laptop", "Business laptop", "Student laptop"]),
    "headphone": ("🎧", ["Wireless headphones", "Noise-cancelling headphones", "Gaming headset"]),
    "earbud": ("🎧", ["True wireless earbuds", "Sports earbuds", "Noise-cancelling earbuds"]),
    "speaker": ("🔊", ["Portable Bluetooth speaker", "Smart speaker", "Soundbar"]),
    "smartwatch": ("⌚", ["Fitness smartwatch", "AMOLED smartwatch", "Kids smartwatch"]),
    "tablet": ("📱", ["10-inch tablet", "Drawing tablet", "Kids tablet"]),
    "camera": ("📷", ["Mirrorless camera", "Action camera", "Instant camera"]),
    "charger": ("🔌", ["Fast charger 65W", "Wireless charger", "Power bank 20000mAh"]),
    "cable": ("🔌", ["USB-C cable", "Lightning cable", "HDMI cable"]),
    "keyboard": ("⌨️", ["Mechanical keyboard", "Wireless keyboard", "Compact keyboard"]),
    "mouse": ("🖱️", ["Wireless mouse", "Gaming mouse", "Ergonomic mouse"]),
    "monitor": ("🖥️", ["27-inch monitor", "Curved gaming monitor", "4K monitor"]),
    "console": ("🎮", ["Gaming console", "Wireless controller", "Handheld console"]),
    "phone case": ("📱", ["Clear phone case", "Leather phone case", "Rugged phone case"]),
    # furniture & home
    "sofa": ("🛋️", ["Three-seater sofa", "L-shaped sofa", "Velvet loveseat", "Sofa bed"]),
    "table": ("🪵", ["Oak dining table", "Coffee table", "Side table", "Extendable table"]),
    "chair": ("🪑", ["Dining chair", "Accent armchair", "Office chair", "Rocking chair"]),
    "bed": ("🛏️", ["King-size bed", "Queen bed frame", "Storage bed"]),
    "wardrobe": ("🚪", ["Two-door wardrobe", "Sliding wardrobe"]),
    "lamp": ("💡", ["Floor lamp", "Table lamp", "Pendant light"]),
    "rug": ("🧶", ["Wool area rug", "Runner rug", "Jute rug"]),
    "shelf": ("📚", ["Wall shelf", "Bookshelf", "Floating shelves"]),
    "desk": ("🪵", ["Writing desk", "Standing desk", "Corner desk"]),
    "cushion": ("🛋️", ["Velvet cushion", "Linen cushion", "Outdoor cushion"]),
    "mattress": ("🛏️", ["Memory foam mattress", "Spring mattress"]),
    # beauty
    "lipstick": ("💄", ["Matte lipstick", "Satin lipstick", "Liquid lipstick"]),
    "serum": ("🧴", ["Vitamin C serum", "Hyaluronic acid serum", "Niacinamide serum"]),
    "moisturiser": ("🧴", ["Daily moisturiser", "Night cream", "Gel moisturiser"]),
    "cream": ("🧴", ["Hydrating face cream", "Hand cream", "Eye cream"]),
    "cleanser": ("🧼", ["Gentle foaming cleanser", "Oil cleanser", "Micellar water"]),
    "sunscreen": ("🧴", ["SPF 50 sunscreen", "Tinted sunscreen"]),
    "perfume": ("🌸", ["Floral eau de parfum", "Oud perfume", "Citrus eau de toilette"]),
    "makeup": ("💄", ["Foundation", "Mascara", "Eyeshadow palette", "Blush"]),
    "skincare": ("🧴", ["Vitamin C serum", "Daily moisturiser", "Gentle cleanser", "SPF 50 sunscreen"]),
    "shampoo": ("🧴", ["Repair shampoo", "Argan oil conditioner", "Hair mask"]),
    "nail polish": ("💅", ["Gel nail polish", "Nude nail polish", "Glitter nail polish"]),
    "soap": ("🧼", ["Handmade lavender soap", "Charcoal soap", "Goat milk soap"]),
    # books & stationery
    "book": ("📚", ["Bestselling novel", "Mystery thriller", "Self-help book", "Children's picture book"]),
    "novel": ("📖", ["Literary novel", "Fantasy novel", "Romance novel", "Mystery novel"]),
    "comic": ("📚", ["Graphic novel", "Manga volume", "Superhero comic"]),
    "notebook": ("📓", ["Dotted notebook", "Leather journal", "Spiral notebook"]),
    "pen": ("🖊️", ["Fountain pen", "Gel pen set", "Brush pens"]),
    "stationery": ("✏️", ["Notebook set", "Pen set", "Sticky notes", "Desk organiser"]),
    "toy": ("🧸", ["Teddy bear", "Building blocks", "Puzzle set", "Remote control car"]),
    # pets & other retail
    "pet food": ("🐾", ["Dry dog food", "Cat food pouches", "Puppy food"]),
    "pet toy": ("🐾", ["Chew toy", "Cat teaser wand", "Squeaky ball"]),
    "sport": ("🏀", ["Football", "Yoga mat", "Dumbbell set", "Skipping rope"]),
    "bicycle": ("🚲", ["Mountain bike", "City bike", "Kids bike"]),
    # repair & services (priced as services)
    "screen replacement": ("📱", ["Screen replacement", "Back glass replacement"]),
    "battery replacement": ("🔋", ["Battery replacement"]),
    "repair": ("🛠️", ["Screen replacement", "Battery replacement", "Charging port repair", "Water damage repair"]),
    "grooming": ("🐾", ["Bath and brush", "Full grooming", "Nail trimming", "Puppy groom"]),
    "haircut": ("💇", ["Men's haircut", "Women's cut and style", "Kids haircut", "Beard trim"]),
    "massage": ("💆", ["Swedish massage", "Deep tissue massage", "Head and shoulder massage"]),
    "facial": ("💆", ["Hydrating facial", "Deep cleansing facial", "Anti-ageing facial"]),
    "cleaning": ("🧹", ["Standard home clean", "Deep clean", "Kitchen deep clean", "Sofa cleaning"]),
    "lesson": ("🎓", ["Single lesson", "Monthly lesson plan", "Exam preparation"]),
    "class": ("🎓", ["Trial class", "Monthly membership", "Private session"]),
    "consultation": ("🗓️", ["Initial consultation", "Follow-up visit", "Online consultation"]),
    "photography": ("📷", ["Portrait session", "Event coverage", "Product photoshoot"]),
    "tutoring": ("🎓", ["Maths tutoring", "English tutoring", "Science tutoring"]),
}

# Synonyms and irregular plurals -> KNOWN key.
ALIASES = {
    "cookies": "cookie", "biscuit": "cookie", "biscuits": "cookie", "pastries": "pastry", "doughnut": "donut",
    "doughnuts": "donut", "loaf": "bread", "loaves": "bread", "breads": "bread", "cakes": "cake",
    "desserts": "dessert", "sweets": "dessert", "icecream": "ice cream", "ice creams": "ice cream",
    "fries": "fries", "chips": "fries", "coffees": "coffee", "teas": "tea", "drinks": "juice", "drink": "juice",
    "beverage": "juice", "beverages": "juice", "shakes": "smoothie", "chocolates": "chocolate",
    "fruits": "fruit", "vegetables": "vegetable", "veggies": "vegetable", "groceries": "grocery", "meals": "meal",
    "food": "meal", "dish": "meal", "dishes": "meal", "noodles": "noodle", "flowers": "flower", "floral": "flower",
    "bouquets": "bouquet", "roses": "rose", "tulips": "tulip", "orchids": "orchid", "lilies": "lily",
    "sunflowers": "sunflower", "plants": "plant", "houseplants": "plant", "gifts": "gift", "hampers": "gift",
    "candles": "candle", "tshirt": "t-shirt", "tshirts": "t-shirt", "t-shirts": "t-shirt", "tee": "t-shirt",
    "tees": "t-shirt", "shirts": "shirt", "hoodies": "hoodie", "jackets": "jacket", "coats": "jacket",
    "coat": "jacket", "dresses": "dress", "gowns": "dress", "denim": "jeans", "trousers": "trouser",
    "pants": "trouser", "kurtas": "kurta", "abayas": "abaya", "scarves": "scarf", "hijab": "scarf",
    "hijabs": "scarf", "sneakers": "sneaker", "trainers": "sneaker", "shoes": "shoe", "boots": "shoe",
    "footwear": "shoe", "heels": "heel", "sandals": "heel", "socks": "sock", "bags": "bag", "handbags": "bag",
    "handbag": "bag", "backpacks": "bag", "purses": "bag", "purse": "bag", "wallets": "wallet",
    "watches": "watch", "glasses": "sunglasses", "shades": "sunglasses", "belts": "belt", "caps": "cap",
    "hats": "cap", "hat": "cap", "rings": "ring", "necklaces": "necklace", "chains": "necklace",
    "earrings": "earring", "bracelets": "bracelet", "bangles": "bracelet", "pendants": "pendant",
    "jewelry": "jewellery", "jewelery": "jewellery", "phones": "phone", "mobiles": "phone", "mobile phones": "phone",
    "smartphones": "phone", "smartphone": "phone", "laptops": "laptop", "headphones": "headphone",
    "earbuds": "earbud", "airpods": "earbud", "speakers": "speaker", "smartwatches": "smartwatch",
    "tablets": "tablet", "cameras": "camera", "chargers": "charger", "power banks": "charger", "cables": "cable",
    "keyboards": "keyboard", "monitors": "monitor", "consoles": "console", "gadgets": "headphone",
    "phone cases": "phone case", "sofas": "sofa", "couch": "sofa", "couches": "sofa", "tables": "table",
    "chairs": "chair", "beds": "bed", "wardrobes": "wardrobe", "lamps": "lamp", "lights": "lamp", "rugs": "rug",
    "carpets": "rug", "shelves": "shelf", "desks": "desk", "cushions": "cushion", "mattresses": "mattress",
    "lipsticks": "lipstick", "serums": "serum", "moisturizer": "moisturiser", "moisturizers": "moisturiser",
    "moisturisers": "moisturiser", "creams": "cream", "cleansers": "cleanser", "perfumes": "perfume",
    "fragrance": "perfume", "fragrances": "perfume", "cosmetics": "makeup", "make-up": "makeup",
    "skin care": "skincare", "shampoos": "shampoo", "soaps": "soap", "books": "book", "novels": "novel",
    "comics": "comic", "manga": "comic", "notebooks": "notebook", "journals": "notebook", "pens": "pen",
    "toys": "toy", "games": "toy", "bikes": "bicycle", "bicycles": "bicycle", "repairs": "repair",
    "haircuts": "haircut", "massages": "massage", "facials": "facial", "lessons": "lesson", "classes": "class",
    "consultations": "consultation", "appointments": "consultation", "pizzas": "pizza", "burgers": "burger",
    "sandwiches": "sandwich", "salads": "salad", "kebabs": "kebab", "tacos": "taco", "pies": "pie",
    "muffins": "muffin", "croissants": "croissant", "brownies": "brownie", "cupcakes": "cupcake",
    "cheesecakes": "cheesecake", "juices": "juice", "smoothies": "smoothie",
}

# Shop words (no product named) -> products typical for that shop.
SHOP_TYPES = {
    "bakery": ["cake", "cupcake", "cookie", "bread", "croissant"], "patisserie": ["pastry", "cake", "croissant"],
    "cafe": ["coffee", "tea", "sandwich", "muffin"], "coffee shop": ["coffee", "tea", "muffin", "croissant"],
    "pizzeria": ["pizza", "pasta", "salad"], "burger": ["burger", "fries", "smoothie"],
    "restaurant": ["burger", "pizza", "pasta", "salad"], "dhaba": ["biryani", "karahi", "kebab"],
    "bbq": ["kebab", "karahi"], "sushi": ["sushi", "noodle"], "dessert": ["dessert", "ice cream", "cheesecake"],
    "ice cream": ["ice cream"], "juice": ["juice", "smoothie"], "grocery": ["grocery", "fruit", "vegetable"],
    "florist": ["bouquet", "rose", "plant"], "flower": ["bouquet", "rose", "tulip", "orchid"],
    "nursery": ["plant"], "bookshop": ["book", "novel", "comic"], "bookstore": ["book", "novel", "comic"],
    "library": ["book", "novel"], "stationery": ["notebook", "pen"], "toy": ["toy"],
    "boutique": ["dress", "kurta", "scarf"], "streetwear": ["t-shirt", "hoodie", "sneaker", "cap"],
    "fashion": ["dress", "shirt", "jeans", "jacket"], "clothing": ["t-shirt", "shirt", "jeans", "jacket"],
    "shoe": ["sneaker", "shoe", "heel"], "jewellery": ["ring", "necklace", "earring", "bracelet"],
    "jeweler": ["ring", "necklace", "earring"], "accessories": ["bag", "watch", "sunglasses", "wallet"],
    "electronics": ["phone", "laptop", "headphone", "smartwatch"], "gadget": ["earbud", "smartwatch", "charger"],
    "mobile shop": ["phone", "phone case", "charger"], "computer": ["laptop", "monitor", "keyboard", "mouse"],
    "gaming": ["console", "headphone", "keyboard", "mouse"], "furniture": ["sofa", "table", "chair", "bed"],
    "home decor": ["lamp", "rug", "cushion", "candle"], "beauty": ["skincare", "makeup", "perfume"],
    "skincare": ["serum", "moisturiser", "cleanser", "sunscreen"], "cosmetic": ["lipstick", "makeup"],
    "salon": ["haircut", "facial"], "barber": ["haircut"], "spa": ["massage", "facial"],
    "pet grooming": ["grooming"], "phone repair": ["repair"], "mobile repair": ["repair"],
    "laptop repair": ["repair"], "pet shop": ["pet food", "pet toy"], "repair": ["repair"],
    "cleaning": ["cleaning"], "tuition": ["tutoring"], "tutor": ["tutoring"], "academy": ["class"],
    "gym": ["class"], "fitness": ["class"], "yoga": ["class"], "clinic": ["consultation"],
    "doctor": ["consultation"], "dentist": ["consultation"], "photographer": ["photography"],
    "photography": ["photography"], "gift": ["gift", "candle", "chocolate"],
}

BUSINESS_DEFAULTS = {
    "food": ["burger", "pizza", "pasta", "salad"], "clothing": ["t-shirt", "shirt", "jeans", "jacket"],
    "electronics": ["phone", "laptop", "headphone", "smartwatch"], "furniture": ["sofa", "table", "chair", "lamp"],
    "beauty": ["serum", "moisturiser", "lipstick", "perfume"], "books": ["novel", "book", "comic"],
    "flowers": ["bouquet", "rose", "tulip", "plant"], "accessories": ["bag", "watch", "sunglasses", "wallet"],
    "jewellery": ["ring", "necklace", "earring", "bracelet"], "repair": ["repair"],
    "services": ["consultation"],
}

PRICE_RANGES = {  # Rs, used for unknown items and spread across variants
    "food": (250, 2400), "clothing": (1500, 8500), "electronics": (2500, 180000), "furniture": (6000, 185000),
    "beauty": (900, 7500), "books": (600, 3500), "flowers": (1200, 9000), "accessories": (1500, 18000),
    "jewellery": (2500, 45000), "repair": (1500, 15000), "services": (1500, 12000),
}
ITEM_PRICES = {  # per-item price bands for known keywords where the business range is too wide
    "cake": (1800, 4500), "cupcake": (250, 450), "cookie": (150, 350), "brownie": (250, 450), "bread": (300, 750),
    "croissant": (300, 550), "pastry": (250, 500), "donut": (200, 350), "muffin": (250, 450), "coffee": (450, 850),
    "tea": (250, 600), "juice": (350, 650), "pizza": (1100, 2600), "burger": (650, 1400), "fries": (300, 550),
    "phone": (35000, 180000), "laptop": (95000, 320000), "headphone": (4500, 45000), "earbud": (3500, 30000),
    "charger": (1500, 6500), "cable": (600, 2000), "phone case": (800, 3000), "smartwatch": (6000, 65000),
    "sofa": (65000, 240000), "chair": (9000, 45000), "table": (15000, 120000), "lamp": (4500, 18000),
    "ring": (3500, 18000), "necklace": (4500, 28000), "earring": (2500, 12000), "bracelet": (3000, 15000),
    "book": (900, 2800), "t-shirt": (1200, 3500), "shirt": (2200, 5500), "jeans": (2800, 6500),
    "jacket": (4500, 14000), "hoodie": (3000, 7500), "sneaker": (4500, 18000), "dress": (3500, 12000),
    "grooming": (1500, 5000), "repair": (2500, 12000), "haircut": (800, 3000), "novel": (900, 2500), "comic": (700, 2200), "bouquet": (2500, 9000), "rose": (1800, 7500),
}

DESCRIPTIONS = {
    "food": "Freshly made {name_l}, prepared to order with quality ingredients.",
    "clothing": "{name} in a comfortable, easy-care fabric. Available in regular sizes.",
    "electronics": "{name} with a full warranty. Tested and ready to use out of the box.",
    "furniture": "{name} built from durable materials, delivered and assembled at home.",
    "beauty": "{name} that suits everyday routines. Dermatologically tested.",
    "books": "{name} available in paperback. Delivered in protective packaging.",
    "flowers": "{name}, hand-arranged on the day of delivery with fresh stems.",
    "accessories": "{name} with quality finishing, built to last.",
    "jewellery": "{name}, hand-finished and gift boxed.",
    "repair": "{name} by trained technicians, with genuine parts and a service warranty.",
    "services": "{name} by experienced staff. Book a time that suits you.",
}
BADGES = ["Bestseller", "New", "", "Popular", "", "Limited", "", "Top Rated"]
_QUALIFIERS = {
    "food": ["Classic", "Signature", "Homemade", "Deluxe"], "clothing": ["Classic", "Everyday", "Premium", "Relaxed"],
    "electronics": ["Standard", "Pro", "Lite", "Plus"], "furniture": ["Modern", "Classic", "Compact", "Deluxe"],
    "beauty": ["Daily", "Intensive", "Gentle", "Travel-size"], "books": ["Paperback", "Hardcover", "Collector's", "Illustrated"],
    "flowers": ["Petite", "Classic", "Grand", "Seasonal"], "accessories": ["Classic", "Minimal", "Premium", "Everyday"],
    "jewellery": ["Classic", "Delicate", "Statement", "Handcrafted"], "repair": ["Standard", "Express", "Premium"],
    "services": ["Basic", "Standard", "Premium"],
}
_GENERIC = {"product", "products", "item", "items", "thing", "things", "stuff", "goods", "range", "variety", "kinds",
            "kind", "types", "type", "lot", "lots", "everything", "online", "order", "orders", "customer", "customers",
            "people", "app", "application", "store", "shop", "business", "brand", "collection", "collections",
            "service", "services", "delivery", "home", "screen", "page", "it", "them", "more"}
_LEAD = re.compile(r"^(?:(?:a|an|the|our|my|their|some|all|any|many|lots of|a lot of|all kinds of|different|various|"
                   r"different kinds of|kinds of|types of|a range of|a variety of|range of|variety of|selection of|"
                   r"fresh|delicious|quality|high quality|best|great|beautiful|amazing)\s+)+")
_TRIGGER = re.compile(
    r"\b(?:sell(?:s|ing)?|sold|offer(?:s|ing)?|serv(?:e|es|ing)|stock(?:s|ing)?|bak(?:e|es|ing)|mak(?:e|es|ing)|"
    r"provid(?:e|es|ing)|specialis(?:e|es|ing) in|specializ(?:e|es|ing) in|deal(?:s|ing)? in|menu (?:of|with|includes?)|"
    r"range of|catalog(?:ue)? of|we have|like)\s+(.+?)"
    r"(?=[.;!?\n(]|\s(?:i|we)\s+(?:want|need|would)|\b(?:where|so that|so|which|that|who|to|with|in a|on a|for my|"
    r"for our|but|because|while|using|via|app|online)\b|$)", re.I)


def _key(word):
    word = word.casefold().strip(" -'\"")
    if word in KNOWN:
        return word
    if word in ALIASES:
        return ALIASES[word]
    for suffix, repl in (("ies", "y"), ("ves", "f"), ("es", ""), ("s", "")):
        if word.endswith(suffix) and len(word) > 3:
            stem = word[: -len(suffix)] + repl
            if stem in KNOWN:
                return stem
            if stem in ALIASES:
                return ALIASES[stem]
    return None


def _match(phrase):
    """KNOWN key for a phrase: the whole phrase, its last two words, or its last word (the head noun)."""
    words = phrase.split()
    for candidate in (phrase, " ".join(words[-2:]), words[-1] if words else ""):
        key = _key(candidate) if candidate else None
        if key:
            return key
    return None


def _singular(phrase):
    words = phrase.split()
    last = words[-1]
    if last.endswith("s") and (last[:-1] in KNOWN or last[:-1] in ALIASES):
        last = last[:-1]
    elif last.endswith("ies") and len(last) > 4:
        last = last[:-3] + "y"
    elif last.endswith(("ches", "shes", "sses", "xes")):
        last = last[:-2]
    elif last.endswith("s") and not last.endswith(("ss", "us", "is")) and len(last) > 3:
        last = last[:-1]
    return " ".join(words[:-1] + [last])


_AMBIGUOUS = {"repair", "class", "lesson", "consultation", "book", "meal", "gift", "cleaning"}
_NOT_PRODUCT_AFTER = r"(?!\s*(?:number|no\b|call|calls|repair|shop|store|case|cases))"


def _named_items(prompt):
    """Product phrases after selling verbs: 'a bakery that sells cakes, cupcakes and cookies'."""
    found = []
    for match in _TRIGGER.finditer(re.sub(r"\s+", " ", prompt)):
        for part in re.split(r",|/|&|\band\b|\bor\b|\bplus\b|\bas well as\b|\balso\b", match.group(1), flags=re.I):
            phrase = _LEAD.sub("", part.strip(" -:'\"").casefold()).strip()
            phrase = re.sub(r"[^a-z0-9' -]", "", phrase).strip()
            words = phrase.split()
            if not words or len(words) > 4 or words[-1] in _GENERIC or all(w in _GENERIC for w in words):
                continue
            if re.search(r"\b(?:customers?|people|users?|them|it|order|book|browse|view|see|add|pay)\b", phrase) and not _match(phrase):
                continue
            found.append((phrase, _match(phrase)))
    return found


def _mentioned_items(prompt):
    """Known product words mentioned anywhere, ignoring names and details ('phone number', 'repair shop')."""
    lowered, found = prompt.casefold(), []
    for word in sorted(set(KNOWN) | set(ALIASES), key=len, reverse=True):
        key = word if word in KNOWN else ALIASES.get(word)
        if key and key not in _AMBIGUOUS and key not in {k for _, k in found} and re.search(
                r"\b" + re.escape(word) + r"\b" + _NOT_PRODUCT_AFTER, lowered):
            found.append((word, key))
    return found


def _unique(items, limit=6):
    seen, result = set(), []
    for phrase, key in items:
        if (key or phrase) not in seen:
            seen.add(key or phrase)
            result.append((phrase, key))
    return result[:limit]


def requested_items(prompt):
    """Product phrases the customer named, in order: [('cupcakes', 'cupcake'), ('handmade silver rings', 'ring')]."""
    return _unique(_named_items(prompt)) or _unique(_mentioned_items(prompt))


def _shop_items(prompt):
    lowered = prompt.casefold()
    for shop, items in sorted(SHOP_TYPES.items(), key=lambda kv: len(kv[0]), reverse=True):
        if re.search(r"\b" + re.escape(shop) + r"(?:s|es)?\b", lowered):
            return [(item, item) for item in items]
    return []


def _price(business, key, index, seed):
    low, high = ITEM_PRICES.get(key) or PRICE_RANGES.get(business, (500, 5000))
    step = (high - low) / 4
    jitter = int(sha256(f"{seed}{index}".encode()).hexdigest()[:4], 16) % max(1, int(step / 2) or 1)
    raw = low + step * (index % 4) + jitter
    unit = 10 if raw < 1000 else 50 if raw < 10000 else 500
    return int(round(raw / unit) * unit) - (10 if raw >= 1000 else 0)


def _photo_backed():
    """Product names that have a checked photo in the shipped library (see scripts/build-image-library.py)."""
    import json
    from pathlib import Path
    try:
        library = json.loads((Path(__file__).resolve().parents[2] / "studio/image_library.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {name for name, entry in library.items() if isinstance(entry, dict) and entry.get("image_url")}


def _variants(phrase, key, business, count):
    if key and key in KNOWN:
        backed = _photo_backed()
        # Variants with a checked photo first, so the catalogue shows real photos rather than icons.
        names = sorted(KNOWN[key][1], key=lambda n: n.casefold() not in backed)
        # Keep the customer's own wording ("handmade silver rings", "garlic bread") as the first product.
        own = _singular(phrase)
        own = own[:1].upper() + own[1:]
        existing = [n for n in names if n.casefold() == own.casefold()]
        if existing:
            names.remove(existing[0])
            names.insert(0, existing[0])
        elif phrase != key and _key(phrase) is None:
            names.insert(0, own)
        return names[:count], KNOWN[key][0]
    qualifiers = _QUALIFIERS.get(business, ["Classic", "Signature", "Premium", "Everyday"])
    return [f"{q} {phrase}" for q in qualifiers][:count], "✦"


def build_products(prompt, business, target=8):
    """Catalogue for the brief: items the customer named first, then items typical for their kind of shop."""
    items = _unique(_named_items(prompt)) or _shop_items(prompt) or _unique(_mentioned_items(prompt)) or [(k, k) for k in BUSINESS_DEFAULTS.get(business, ["product"])]
    per_item = max(1, min(4, -(-target // len(items))))
    rows = []
    for phrase, key in items:
        names, icon = _variants(phrase, key, business, per_item)
        category = phrase if not key else key
        category = category[:1].upper() + category[1:]
        category = category if category.endswith("s") or key in {"grooming", "cleaning", "repair", "skincare", "makeup", "jewellery", "stationery", "tutoring", "photography"} else category + "s"
        for index, name in enumerate(names):
            rows.append((name, key or phrase, icon, category, index))
    # Interleave categories so the first screen shows variety, then trim.
    rows.sort(key=lambda r: r[4])
    rows = rows[:target]
    seed = sha256(prompt.encode()).hexdigest()[:8]
    template = DESCRIPTIONS.get(business, "{name}, carefully selected and ready to order.")
    return [
        {
            "id": str(i + 1),
            "name": name,
            "price": _price(business, key, index, seed + name),
            "icon": icon,
            "image_url": "",
            "badge": BADGES[i % len(BADGES)],
            "rating": round(4.5 + (int(sha256((seed + name).encode()).hexdigest()[:2], 16) % 6) / 10, 1),
            "category": category,
            "description": template.format(name=name, name_l=name[:1].lower() + name[1:]),
            "search_term": name,
            "head_noun": (key or _singular(phrase).split()[-1]),
        }
        for i, (name, key, icon, category, index) in enumerate(rows)
    ]


_STORY = {
    "food": "made fresh to order and delivered to your door",
    "clothing": "chosen for comfort, fit and everyday style",
    "electronics": "genuine, tested and backed by warranty",
    "furniture": "built to last and delivered to your home",
    "beauty": "gentle, effective and dermatologically tested",
    "books": "picked by readers, for readers",
    "flowers": "hand-arranged with fresh stems on the day of delivery",
    "accessories": "finished with care and made to last",
    "jewellery": "handcrafted, hand-finished and gift boxed",
    "repair": "done by trained technicians with genuine parts",
    "services": "delivered by experienced, friendly professionals",
}
_PROMISE = {
    "food": ("Freshness promise", "Everything is prepared on the day you order. If something isn't right, we'll make it right."),
    "clothing": ("Easy returns", "Not the right fit? Exchange or return unworn items within 7 days."),
    "electronics": ("Genuine & guaranteed", "Every product is genuine and covered by warranty, with support when you need it."),
    "furniture": ("Built to last", "Solid materials, careful assembly and delivery to your room of choice."),
    "beauty": ("Kind to your skin", "Tested formulas and clear ingredient lists, so you know what you're using."),
    "books": ("Packed with care", "Every book is checked and packed to arrive in perfect condition."),
    "flowers": ("Fresh or free", "If your flowers don't arrive fresh, we'll replace them at no cost."),
    "accessories": ("Quality checked", "Every piece is inspected before it leaves us."),
    "jewellery": ("Made to treasure", "Hand-finished pieces, gift boxed, with free resizing on rings."),
    "repair": ("Service warranty", "Genuine parts and a warranty on every repair we do."),
    "services": ("Satisfaction promise", "If you're not happy with a visit, tell us and we'll put it right."),
}


def about_copy(name, business, products):
    """About-screen text built from the app's own name, business and product categories."""
    categories = list(dict.fromkeys(p.get("category", "").casefold() for p in products if p.get("category")))[:3]
    offering = (", ".join(categories[:-1]) + " and " + categories[-1]) if len(categories) > 1 else (categories[0] if categories else "")
    story = f"{name} offers {offering}, {_STORY.get(business, 'chosen with care')}." if offering else \
        f"{name}: {_STORY.get(business, 'chosen with care')}."
    title, promise = _PROMISE.get(business, ("Our promise", "Quality you can rely on, every time."))
    return {"story": story, "promise_title": title, "promise": promise}


_PLACEHOLDER_NAMES = {"my collection", "the everyday edit", "crave kitchen", "forma living", "my app", "untitled"}


def brand_name(prompt, current):
    """The business name the brief gives ("a bakery called Sweet Crumbs"), used when the name box still holds a
    placeholder. A name the customer typed themselves always wins."""
    if current.strip().casefold() not in _PLACEHOLDER_NAMES or current.strip().casefold() in prompt.casefold():
        return current
    match = re.search(r"\b(?:called|named|brand(?:ed)? as|name is)\s+[\"']?((?:[A-Z0-9][\w'&-]*)(?:\s+(?:&\s+)?[A-Z0-9][\w'&-]*){0,3})",
                      prompt)
    return match.group(1).strip()[:60] if match else current
