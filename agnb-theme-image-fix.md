# All Glass No Brakes: product image fix (theme)

**Store:** all-glass-no-brakes.myshopify.com (password protected)
**Theme:** "AGNB — July updates" (Skeleton base, custom), stylesheet `agnb.css`
**Checked:** Nov 30, 2026

## The problem

Hedayet's edited product photos are 4:5 portrait (1280×1600). The theme crops them to squares, then shows them in short, wide boxes with `contain`. That causes the two issues he reported: products cut off at the top and bottom, and empty bars on the sides.

| Where | What it does now | What you see |
|---|---|---|
| Homepage category tiles, `.photo-frame` (inside `.photo-strip`) | `background-image` with `background-size: contain` in a 505×347 landscape box | Wide empty bars left and right of each image |
| Collection grid, `.product-photo` | Loads `…_600x600_crop_center.jpg`, shows it in a 300×220 box with `object-fit: contain` | The square crop cuts about 20% off the top and bottom (necklace cords cut off), then the wide box adds side gaps |
| Product page main image, `.product-page-gallery` | Loads `…_900x900_crop_center.jpg` in a 530×530 image box | Same top and bottom crop on the main image |
| Product page thumbnails, `.pg-thumbs` | `150x150_crop_center`, `object-fit: cover` | OK to keep square, or change to 4:5 to match |

## The fix

### 1. Stop the square crop in Liquid

Find the image tags in the collection card snippet and the product gallery section/snippet. They will look like one of these:

```liquid
{{ image | image_url: width: 600, height: 600, crop: 'center' }}
{{ image | img_url: '600x600', crop: 'center' }}
```

Request by width only so Shopify keeps the original ratio:

```liquid
{{ image | image_url: width: 600 }}   {# collection card #}
{{ image | image_url: width: 1200 }}  {# product page main image #}
```

Better still, use `image_tag` with widths so retina screens get a sharp image:

```liquid
{{ image | image_url: width: 1200 | image_tag: widths: '400, 600, 900, 1200', sizes: '(min-width: 990px) 33vw, 50vw', loading: 'lazy', alt: image.alt }}
```

### 2. Make every image box 4:5 in `agnb.css`

```css
/* Homepage category tiles */
.photo-frame {
  aspect-ratio: 4 / 5;
  height: auto;              /* remove any fixed height */
  background-size: cover;
  background-position: center;
}

/* Collection grid cards */
.product-photo {
  aspect-ratio: 4 / 5;
  overflow: hidden;
}
.product-photo img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

/* Product page main image */
.product-page-gallery img:first-of-type,
.product-page-gallery .main-image img {   /* adjust to the real selector */
  width: 100%;
  height: auto;
  aspect-ratio: 4 / 5;
  object-fit: cover;
}
```

When the box and the image are both 4:5, `cover` fills the box exactly, with nothing cut off and no gaps. Remove any fixed `height` or `max-height` on these containers, because those are what make them landscape now.

**Homepage tiles:** at 4:5, each tile in the 3-column strip becomes about 505×630, which is taller than now. If that's too tall, narrow the strip or cap the tile width, but keep the 4:5 ratio.

### 3. Check after the change

- Homepage: no side bars on the Pets & Wildlife / Ash Memorials / Jewelry tiles.
- `/collections/jewelry`: full necklace cord and bail visible on every card, no side gaps.
- A product page, e.g. `/products/honeybee-clear-glass-bee-pendant`: full product visible in the main image.
- Check on mobile too.

## Content: Jewelry products still without edited 4:5 images

From `/collections/jewelry/products.json`, 39 of 48 products are all 4:5. These 9 still have at least one image that isn't:

| Product | Images not 4:5 | Example size |
|---|---|---|
| little-guy-clover | 1 of 1 | 1500×2000 (3:4) |
| little-guy-sky | 1 of 1 | 1500×2000 |
| little-guy-rosie | 1 of 1 | 1500×2000 |
| little-guy-sunny | 2 of 2 | 1200×1600 |
| little-guy-berry | 2 of 2 | 1200×1600 |
| little-guy-besties-glass-critter-pendant-set | 3 of 3 | 800×533 (landscape) |
| dewdrop-glass-orb-cascade-earrings | 1 of 6 | 1200×1600 |
| luna-crescent-moon-glass-pendant | 1 of 5 | 1168×1600 |
| tendril-spiral-glass-drop-earrings | 2 of 10 | 1200×1600 |

Clover, Sky and Rosie were re-uploaded on Nov 24 but are still 3:4, which suggests the wrong files went up. Ask Hedayet for the edited 4:5 versions of these, then replace them in Shopify admin. Until they're replaced, these show with a slight crop under `cover`; the Besties set is landscape and will crop hard.
